"""在线会话的查询和强退。

和 `service.py` 分开，因为两边改动的理由不一样：这几个用例跟着管理端那张表格走（筛什么、
怎么分页、能不能强退别人），登录跟着认证需求走。合在一起时 `AuthService` 那七个依赖里，
本模块只用得上令牌仓储一个。

不调 `AuthService`，也不被它调。登录挤设备、登出销毁会话动的是同一批 key，那是
`repository.py` 的事，两个用例之间没有依赖。
"""

from __future__ import annotations

from app.core.pagination import PageResult, PageWindow
from app.modules.auth.online.device_filter import DeviceFilter
from app.modules.auth.repository import TokenRepository
from app.modules.auth.session import AuthSession, OnlineDevice


class OnlineService:
    def __init__(self, tokens: TokenRepository) -> None:
        self._tokens = tokens

    async def list_devices(self, me: AuthSession) -> list[OnlineDevice]:
        """当前用户还登着的设备，最近登录的排在前面。管理端查别人走 `list_user_devices`。"""
        return await self._tokens.list_devices(me.tenant_id, me.user_id)

    async def kick_device(self, me: AuthSession, sid: str) -> None:
        """下线自己名下的某一台设备，也可以是当前这台。

        那台不存在、已经下线过、或者根本不是自己的，都当作已经完成。这类动作重复调用不该
        报错，"这个 sid 存不存在"也不值得如实回答。
        """
        await self._tokens.revoke(me.tenant_id, me.user_id, sid)

    async def kick_other_devices(self, me: AuthSession) -> int:
        """下线除当前这台之外的所有设备，返回下线了几台。"""
        return await self._tokens.revoke_others(me.tenant_id, me.user_id, keep_sid=me.sid)

    async def list_user_devices(self, tenant_id: str, user_id: int) -> list[OnlineDevice]:
        """某个账号的在线设备。管理端查别人用，没有"本机"这个概念。"""
        return await self._tokens.list_devices(tenant_id, user_id)

    async def list_tenant_devices(
        self, tenant_id: str, criteria: DeviceFilter, window: PageWindow
    ) -> PageResult[OnlineDevice]:
        """整个租户还在线的会话，最近登录的在前。管理端的在线用户列表。

        筛选和分页都在读完之后做。索引里可能有已经过期的 sid，只有把设备读出来才知道哪些
        还活着，所以按 ZSET 下标分页会每页都少几条、总数也对不上。
        """
        devices = await self._tokens.list_tenant_devices(tenant_id)
        if criteria.ip:
            devices = [online for online in devices if online.device.ip == criteria.ip]
        if criteria.username:
            devices = [online for online in devices if online.device.username == criteria.username]

        # total 给的是筛完的总条数，不是这一页的——分页控件靠它算一共有几页
        return PageResult(
            records=devices[window.offset : window.offset + window.size],
            total=len(devices),
        )

    async def kick_session(self, tenant_id: str, sid: str) -> None:
        """管理端强退一台设备，不需要先知道它属于谁——`sid` 直接取自全站在线列表那一行。

        只踢得到本租户的：`tenant_id` 取自调用者自己的会话。踢不到（已经下线、或者根本是
        别的租户的）一样当作完成，同 `kick_device`。
        """
        await self._tokens.revoke_session(tenant_id, sid)

    async def kick_user(self, tenant_id: str, user_id: int) -> int:
        """下线一个账号的全部设备，返回下线了几台。

        停用账号、重置密码、管理员强退都走这一条。**它不判调用方有没有资格**，那是调用它的
        用例或者接口上那道依赖该管的事，这里只负责把会话作废这件事做干净。

        用户模块以后加"停用账号"时调它，这样停用就是立刻生效的，不用等一个访问令牌的有效期。
        """
        return await self._tokens.revoke_all(tenant_id, user_id)
