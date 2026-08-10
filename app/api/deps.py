"""共享的 FastAPI 依赖。

别名直接指向 infra 那几个惰性单例工厂，中间不包一层。曾经每个设施都有一个只做 `return`
的转发函数，理由写的是"测试里可以 override 掉"——那个理由不成立：`dependency_overrides`
的 key 可以是任何 callable，`Depends(get_redis_client)` 配
`dependency_overrides[get_redis_client]` 完全等价。包一层换不来任何替换能力，只多出五个空
函数和三条"它确实转发了"的同义反复测试。`SessionDep` 从来就是直接指 `session_scope` 的，
现在其余几个和它一致了。

infra 侧另有 `set_redis_client()` / `set_mailer()` / `set_sms_sender()` / `set_registry()`，
那是给定时任务、CLI、消息消费者用的——它们拿不到 Request，走不了 FastAPI 的依赖解析。
"""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.db import session_scope
from app.infra.mail import Mailer, get_mailer
from app.infra.oss import StorageFactory, get_storage_factory
from app.infra.realtime import (
    ConnectionRegistry,
    InboundDispatcher,
    get_dispatcher,
    get_registry,
)
from app.infra.redis import PrefixedRedis, get_redis_client
from app.infra.sms import SmsSender, get_sms_sender

# key 的前缀和租户段由客户端自动加，业务侧写裸 key
RedisDep = Annotated[PrefixedRedis, Depends(get_redis_client)]
# 每次发信新建 SMTP 连接，进程里不留要释放的资源
MailerDep = Annotated[Mailer, Depends(get_mailer)]
# 默认 SMS_PROVIDER=log，只把短信写进日志不往外发
SmsSenderDep = Annotated[SmsSender, Depends(get_sms_sender)]
# 按配置复用对象存储客户端。配置本身从 sys_oss_config 读，不在这里
StorageFactoryDep = Annotated[StorageFactory, Depends(get_storage_factory)]
# WebSocket 和 SSE 共用这一张注册表
RegistryDep = Annotated[ConnectionRegistry, Depends(get_registry)]
# 上行消息按 type 找处理器的路由表，处理器由各模块在启动时登记
DispatcherDep = Annotated[InboundDispatcher, Depends(get_dispatcher)]
# 拿到的会话没有自动提交，写完要自己 commit
SessionDep = Annotated[AsyncSession, Depends(session_scope)]
