"""登录日志的用例入口。外部模块只调这里，不碰 models.py 和 repository.py。

写入对应 RuoYi 的 `SysLoginService.recordLogininfor()` + `SysLogininforServiceImpl` 那个监听器，
查询和清理对应同一个 Service 里的 `selectPageLogininforList` / `deleteLogininforByIds` /
`cleanLogininfor`。

写入这一路，RuoYi 把它做成异步事件（`@Async` + `@EventListener`），是因为它的监听器里要调一次
IP 归属地查询（一个外部 HTTP 请求）；这里没有那一步，一次登录就一条 INSERT，同步写完更简单，也不用
担心进程退出时队列里还压着没落库的记录。量级也不同：操作日志每个写接口都记，所以那边有队列
（`app/core/operlog`）。

**这一层不吞异常。** 写失败要让调用方知道，由它决定能不能忽略 —— 登录成功了却记不下日志，
是继续放行还是拒绝，是认证侧的决定，不是日志侧的。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import datetime

import structlog
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow
from app.core.useragent import parse
from app.infra.ipregion import get_ip_region
from app.modules.logininfor.constants import (
    BROWSER_MAX_LENGTH,
    CLIENT_KEY_MAX_LENGTH,
    DEVICE_TYPE_MAX_LENGTH,
    EXPORT_PAGE_SIZE,
    IP_MAX_LENGTH,
    LOCATION_MAX_LENGTH,
    MESSAGE_MAX_LENGTH,
    OS_MAX_LENGTH,
    USERNAME_MAX_LENGTH,
    LoginStatus,
)
from app.modules.logininfor.exceptions import LoginInfoNotFound
from app.modules.logininfor.listing import LoginInfoCriteria
from app.modules.logininfor.models import LoginInfo
from app.modules.logininfor.repository import LoginInfoRepository

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class LoginAttempt:
    """一次登录 / 登出 / 注册事件，是本模块给外部模块的契约。

    `username` 记的是"这次用的是谁"，不要求是库里存在的账号：登录失败时它就是用户填错的
    那个串，甚至可能是攻击者随便试的一个名字。这正是这张表的价值所在。
    """

    tenant_id: str
    username: str
    status: LoginStatus
    message: str
    ip: str | None = None
    user_agent: str | None = None
    client_key: str | None = None
    device_type: str | None = None


@dataclass(frozen=True, slots=True)
class LoginInfoView:
    """一条登录日志的对外视图。字段和表结构一一对应，这张表本来就是流水，没有要算的东西。"""

    id: int
    user_name: str
    client_key: str
    device_type: str
    status: str
    ipaddr: str
    login_location: str
    browser: str
    os: str
    msg: str
    login_time: datetime | None


def _view(entry: LoginInfo) -> LoginInfoView:
    return LoginInfoView(
        id=entry.id,
        user_name=entry.user_name,
        client_key=entry.client_key,
        device_type=entry.device_type,
        status=entry.status,
        ipaddr=entry.ipaddr,
        login_location=entry.login_location,
        browser=entry.browser,
        os=entry.os,
        msg=entry.msg,
        login_time=entry.login_time,
    )


class LoginInfoService:
    def __init__(self, session: AsyncSession, repository: LoginInfoRepository) -> None:
        self._session = session
        self._repository = repository

    async def list_logins(
        self, criteria: LoginInfoCriteria, page: PageWindow
    ) -> PageResult[LoginInfoView]:
        """分页查登录日志。"""
        result = await self._repository.page(criteria, page)
        return result.map(_view)

    async def iter_export_pages(
        self, criteria: LoginInfoCriteria, *, size: int = EXPORT_PAGE_SIZE
    ) -> AsyncIterator[list[LoginInfoView]]:
        """按页交出导出数据，整张表不同时进内存。

        用 offset 翻页，所以导出期间新登录的记录会把后面的行往后推，页边界上可能重复一行。
        这张表一直在追加，换成按 id 游标能避免，但那样就不支持按任意列排序了，而导出要跟着
        列表页的排序走。
        """
        current = 1
        while True:
            result = await self.list_logins(criteria, PageWindow(current, size))
            if not result.records:
                return
            yield result.records
            if current * size >= result.total:
                return
            current += 1

    async def delete(self, info_ids: Sequence[int]) -> None:
        """删一批登录日志。一次调用一个事务，有一条不存在就整批都不删。

        RuoYi 会把不存在的 id 静默跳过，这里抛 404：批量删是从列表页勾出来的，勾中的记录已经
        不在库里说明这一页的数据过期了（多半是别人刚清空过），静默成功会让操作者以为自己删掉
        了别的东西。
        """
        existing = await self._repository.existing_ids(info_ids)
        missing = [info_id for info_id in info_ids if info_id not in existing]
        if missing:
            raise LoginInfoNotFound(missing[0])

        await self._repository.delete_by_ids(info_ids)
        await self._session.commit()

    async def clean(self) -> None:
        """清空当前租户的登录日志。一次调用一个事务。

        删了多少条只进日志：这是一次不可逆的操作，出问题时要能对上"谁在什么时候清掉了多少"，
        而接口只回一句"清空成功"。
        """
        removed = await self._repository.delete_all()
        await self._session.commit()
        logger.info("清空登录日志", removed=removed)

    async def record(self, attempt: LoginAttempt) -> None:
        """记一条登录日志，自成一个事务。

        单独提交，不搭别人的车：登录失败那条记录必须留下来，而那次请求接着就要抛异常，
        跟着业务事务走的话会被一起回滚 —— 一张查不到失败记录的登录日志表没有意义。
        """
        browser, os_name = parse(attempt.user_agent)
        entry = LoginInfo(
            tenant_id=attempt.tenant_id,
            user_name=_fit(attempt.username, USERNAME_MAX_LENGTH),
            client_key=_fit(attempt.client_key, CLIENT_KEY_MAX_LENGTH),
            device_type=_fit(attempt.device_type, DEVICE_TYPE_MAX_LENGTH),
            status=attempt.status,
            ipaddr=_fit(attempt.ip, IP_MAX_LENGTH),
            login_location=_fit(get_ip_region().locate(attempt.ip), LOCATION_MAX_LENGTH),
            browser=_fit(browser, BROWSER_MAX_LENGTH),
            os=_fit(os_name, OS_MAX_LENGTH),
            msg=_fit(attempt.message, MESSAGE_MAX_LENGTH),
            # 时间取数据库的时钟，和审计字段、sys_user.login_date 用的是同一个。应用侧算好
            # 再传的话，多个节点之间的时钟差会直接写进这一列，排查登录问题时对不上。
            login_time=func.now(),
        )
        await self._repository.add(entry)
        await self._session.commit()


def _fit(value: str | None, limit: int) -> str:
    """超长就截断，不抛错。

    这些值都来自请求头或用户输入，长度不受我们控制。为一个超长的 UA 让登录失败，
    是拿主流程给旁路的字段陪葬。
    """
    if not value:
        return ""
    return value[:limit]
