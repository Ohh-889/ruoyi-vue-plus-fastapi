"""运行期资源的启停：连接池、后台协程、ORM 监听器。

和 `app/bootstrap.py` 的分工：这里管**一次运行**里活着的东西（起得来、关得掉），bootstrap
管**进程级**的一次性装配（日志、异常映射表、命令路由表）。分开是因为两者的生命周期不同 ——
测试里每个 TestClient 都会把 lifespan 跑一遍，而进程级的表只配一次。
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.core.operlog import OperLogRecorder, close_recorder, set_recorder
from app.core.taskqueue import start_task_runners, stop_task_runners
from app.core.taskqueue.runtime import INSTANCE_ID as TASK_INSTANCE_ID
from app.infra.db import close_engine, get_engine, get_session_factory
from app.infra.db.scoping import install_audit_filling, install_tenant_scoping
from app.infra.ipregion import IpRegion, set_ip_region
from app.infra.ipregion.xdb import BUNDLED_V4_XDB, Ip2RegionLookup
from app.infra.mail import get_mailer
from app.infra.oss import close_storage_factory
from app.infra.realtime import close_realtime, start_realtime
from app.infra.redis import close_redis_client, get_redis_client
from app.infra.sms import close_sms_sender, get_sms_sender
from app.modules.notification.snowflake import start_snowflake, stop_snowflake
from app.modules.operlog.sink import DbSink


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """把运行期资源建起来，退出时按相反顺序拆掉。

    关闭顺序必须是启动顺序的严格倒序：后建的依赖先建的（realtime 用 redis、操作日志的 sink
    用数据库），反了的话协程会在已经关掉的连接上醒来 —— 报错点离原因很远，而且只在关停时
    才复现。用 `AsyncExitStack` 就是为了让这件事由结构保证：每一步的清理紧挨着它的建立登记，
    栈按 LIFO 退出，没有第二处需要同步维护的顺序。
    """
    settings = get_settings()

    async with AsyncExitStack() as stack:
        # 提前建好连接池，配置有问题在启动时就暴露
        redis = get_redis_client()
        stack.push_async_callback(close_redis_client)

        get_mailer()  # 同理：TLS 开关冲突这类配置错，要在启动时炸而不是等第一封信
        # 同理：认不出的 SMS_PROVIDER、缺失的服务商凭据要在启动时炸而不是等第一条验证码
        get_sms_sender()
        stack.push_async_callback(close_sms_sender)

        # IP 归属地库。默认用仓库自带的 v4 那份，配了路径才换；库文件不对在这里炸，不然
        # 归属地会静悄悄地全变成"未知"。v6 的库没进仓库，不配就不装。
        ip_lookup = Ip2RegionLookup(
            v4_path=settings.ip_region_v4_xdb_path or str(BUNDLED_V4_XDB),
            v6_path=settings.ip_region_v6_xdb_path or None,
        )
        # 先摘单例再撤映射：反过来的话，退出期间还在写的日志会撞上已经关掉的映射
        stack.callback(ip_lookup.close)
        set_ip_region(IpRegion(ip_lookup))
        stack.callback(set_ip_region, None)

        # 对象存储客户端是按需建的（配置存在数据库里，启动时还不知道有几套），这里只登记
        # 关闭。不建的话，进程退出时那些 aiohttp 连接池会被 GC 抱怨"session 未关闭"。
        stack.push_async_callback(close_storage_factory)

        # 只能暴露连接串本身的语法错误：建引擎不连接，连不上要等第一条 SQL
        get_engine()
        stack.push_async_callback(close_engine)

        # ORM 的自动拼接。审计列什么部署都要填；租户条件只有多租户部署才补，单租户装了也是
        # 每条语句多补一个恒真的 tenant_id = '000000'。
        #
        # 不登记卸载：监听器挂在 Session 类上是全进程生效的，装两遍是空操作（见 scoping
        # 里的 _listen），而退出时卸掉会让同进程里后续不经 lifespan 的 ORM 操作丢掉审计列。
        install_audit_filling()
        if settings.tenant_enabled:
            install_tenant_scoping()

        # 操作日志落库。放在这里而不是 import 期：sink 要拿会话工厂，而工厂要先有引擎。
        set_recorder(OperLogRecorder(DbSink(get_session_factory())))
        stack.push_async_callback(close_recorder)

        await start_realtime(redis)
        stack.push_async_callback(close_realtime)

        if settings.notify_enabled:
            # 雪花要排在 relay 之前：relay 派发的任务会发号，没有发号器会直接抛。
            # 这一步会真的连 Redis（租机器号），所以跟着 NOTIFY_ENABLED 走。
            await start_snowflake(redis, instance_id=TASK_INSTANCE_ID)
            stack.push_async_callback(stop_snowflake)

        await start_task_runners(get_session_factory())
        stack.push_async_callback(stop_task_runners)

        yield
