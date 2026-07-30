"""登录会话的生命周期：登录、续签、登出，以及"这张令牌是谁"。

本模块自己不碰任何表。用户和租户各自的规则留在各自的模块里，这一层只决定"先验什么、
再验什么"。令牌是本模块自己的东西，存取在 repository.py。

自助注册不在这里，见 registration.py：它和令牌没有关系，改动的理由也不一样。

登录日志（`sys_logininfor`）记在 `journal.py`。RuoYi 把 `recordLogininfor` 撒在五个策略和
注册服务里，一共八处，加一种登录方式就得记得再抄一遍；这里所有方式共用 `login` 里的那一个
try/except，策略只管认人。
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from app.modules.auth.constants import GrantType
from app.modules.auth.exceptions import (
    AccessTokenExpired,
    AccessTokenRotated,
    ClientIdMismatch,
    InvalidRefreshToken,
    NotAuthenticated,
)
from app.modules.auth.journal import (
    LOGIN_SUCCESS_MESSAGE,
    LOGOUT_MESSAGE,
    UNKNOWN_CALLER,
    Caller,
    LoginJournal,
    failure_message,
)
from app.modules.auth.repository import TokenRepository
from app.modules.auth.schemas import LoginRequest, LoginTokenResponse
from app.modules.auth.session import AuthSession, RefreshRecord, digest, new_token
from app.modules.auth.strategies import LoginStrategy
from app.modules.client.service import AuthorizedClient, ClientService
from app.modules.logininfor.constants import LoginStatus
from app.modules.tenant.service import TenantService
from app.modules.user.service import AuthenticatedUser, UserService


def _client_of(record: AuthSession | RefreshRecord) -> AuthorizedClient | None:
    """把会话里存的那三列还原成客户端。加这几个字段之前签发的老会话拿到 None。"""
    if record.client_id is None:
        return None
    return AuthorizedClient(
        client_id=record.client_id,
        client_key=record.client_key,
        device_type=record.device_type,
    )


class AuthService:
    def __init__(
        self,
        users: UserService,
        tenants: TenantService,
        clients: ClientService,
        journal: LoginJournal,
        tokens: TokenRepository,
        # 值写成 LoginStrategy[Any]：注册表是按运行时的 tag 取实现的，每个实现只认自己那
        # 一种请求体，"取出来的正好配得上这次的请求体"静态类型表达不了，保证它的是
        # schemas 里的 discriminator。
        strategies: Mapping[GrantType, LoginStrategy[Any]],
        *,
        access_ttl: timedelta,
    ) -> None:
        self._users = users
        self._tenants = tenants
        self._clients = clients
        self._journal = journal
        self._tokens = tokens
        self._strategies = strategies
        self._access_ttl = access_ttl

    async def login(
        self, request: LoginRequest, *, caller: Caller = UNKNOWN_CALLER
    ) -> LoginTokenResponse:
        """登录，成功后签发一对令牌。

        校验顺序：客户端 → 租户 → 这种方式自己的凭据。客户端在最前面：一个没登记或者被停掉
        的端，不该拿登录接口去试租户和账号存不存在；凭据放最后，前面任何一步失败都不该泄漏
        "这个账号存不存在"。

        认人那一步交给 `strategies`，各方式验什么、按什么顺序验，在它们自己的类里。这里往下
        （记登录、发令牌）所有方式完全一样，所以不进策略。

        成功和失败都要记进登录日志。失败那条尤其重要——它是"有人在试这个账号"的唯一证据。
        """
        client: AuthorizedClient | None = None
        try:
            client = await self._clients.ensure_grant_allowed(request.client_id, request.grant_type)
            await self._tenants.ensure_usable(request.tenant_id)

            # 取得出来是 schemas 里那个 discriminator 保证的：请求体能构造出来，就说明这个
            # grant_type 有对应的变体，而变体和实现配不配套由 test_strategies.py 盯着。
            user = await self._strategies[request.grant_type].identify(request)
        except Exception as exc:
            # 只记一笔就原样上抛，异常该怎么变成 HTTP 还是异常处理器的事。这里捕获 Exception
            # 而不是某个基类：任何一种失败都值得记，包括我们没预料到的那种。
            await self._journal.record(
                tenant_id=request.tenant_id,
                username=request.identity,
                status=LoginStatus.FAIL,
                message=failure_message(exc),
                caller=caller,
                client=client,
            )
            raise

        # 先记登录信息再发令牌。反过来的话，这一步失败会让接口返回 500，而令牌已经写进
        # redis 了，前端没收到也就不会用，那条会话要挂到过期才消失。
        await self._users.record_login(user.id, caller.ip)
        # 记的是库里那个账号名，不是用户填的东西：邮箱登录填的是邮箱，两条日志要能对到同一个人
        await self._journal.record(
            tenant_id=user.tenant_id,
            username=user.username,
            status=LoginStatus.SUCCESS,
            message=LOGIN_SUCCESS_MESSAGE,
            caller=caller,
            client=client,
        )
        return await self._issue(user, client)

    async def refresh(self, refresh_token: str) -> LoginTokenResponse:
        """拿刷新令牌换一对新的。

        旧的两张当场作废，所以一张刷新令牌只能用一次；被偷走的那张一旦被真正的用户先用掉，
        攻击者手上那张就失效了。

        这里会重新查库，账号被停用、被删、租户过期都在这一步生效：访问令牌的有效期因此
        也是"封号之后最长还能用多久"的上限。
        """
        record = await self._tokens.take_refresh(digest(refresh_token))
        if record is None:
            raise InvalidRefreshToken("刷新令牌不存在或已经用过")

        await self._tokens.rotate_access(record.access_digest)
        await self._tenants.ensure_usable(record.tenant_id)
        user = await self._users.get_active(record.user_id)

        # 客户端不重查，原样带过去。这里没有 clientId 可校验，重查也只是拿同一行数据；
        # "续签时客户端被停用了还能不能续"是另一件事，见 README 的缺口。
        return await self._issue(user, _client_of(record))

    async def logout(self, token: str, *, caller: Caller = UNKNOWN_CALLER) -> None:
        """登出，把这次登录的两张令牌一起删掉。

        令牌已经失效时不报错。报错的话，"点登出 → 网络超时 → 再点一次"会弹一个红框，
        而这次登出其实是成功的。同理，那种情况下也不记日志：会话都查不到了，记不出是谁。
        """
        session = await self._tokens.take(digest(token))
        if session is None:
            return

        await self._tokens.delete_refresh(session.refresh_digest)
        await self._journal.record(
            tenant_id=session.tenant_id,
            username=session.username,
            # 登出是成功完成的动作。这张表的 status 只有成功/失败两个值，分不出它和登录，
            # 靠 msg 区分——跟着 RuoYi 的表结构走。
            status=LoginStatus.SUCCESS,
            message=LOGOUT_MESSAGE,
            caller=caller,
            # 登录时存进会话的那个端。不存的话这里只能留空——登出请求里没有 clientId，
            # 而且这时候已经没有任何东西能指回那一行了。
            client=_client_of(session),
        )

    async def resolve(self, token: str) -> AuthSession:
        """校验访问令牌，返回它背后的登录会话。每个需要登录的接口都会走这里。

        "不认识"和"过期了"分成两个异常，因为前端要按这两种走完全不同的路：一个跳登录页，
        一个自动续签后重放。会话记录之所以能撑到过期之后还查得到，见 repository.save。

        查不到时会多问一次"是不是被续签换掉的"。只有失败路径付这次开销，正常请求一次读到底。
        """
        access_digest = digest(token)
        session = await self._tokens.load(access_digest)
        if session is None:
            if await self._tokens.was_rotated(access_digest):
                raise AccessTokenRotated("访问令牌已经被续签换掉")
            raise NotAuthenticated("访问令牌不存在或已失效")
        if session.is_expired(datetime.now(UTC)):
            raise AccessTokenExpired("访问令牌已过期")
        return session

    async def resolve_for_connection(
        self, token: str, *, client_id: str | None, require_client_id: bool
    ) -> AuthSession:
        """长连接握手用：验令牌，再确认连过来的是当初签发它的那个端。

        比 resolve 多这一道，是因为长连接只在握手时核一次凭据，之后几个小时都不再核。
        握手的 token 还常常走查询参数，会留在代理访问日志里；绑上 client_id，捡到令牌的人
        还得再猜对一个值才连得上。
        """
        session = await self.resolve(token)
        if require_client_id and (client_id is None or session.client_id != client_id):
            raise ClientIdMismatch("clientId 与签发令牌的端不一致")
        return session

    async def _issue(
        self, user: AuthenticatedUser, client: AuthorizedClient | None
    ) -> LoginTokenResponse:
        """签发一对令牌。登录和续签共用，两条路发出来的东西必须完全一样。

        客户端信息一路带进会话和刷新记录：登出要记进登录日志，在线会话列表也要显示它。
        """
        access, refresh = new_token(), new_token()
        access_digest, refresh_digest = digest(access), digest(refresh)
        now = datetime.now(UTC)

        await self._tokens.save(
            access_digest=access_digest,
            session=AuthSession(
                user_id=user.id,
                tenant_id=user.tenant_id,
                username=user.username,
                nickname=user.nickname,
                dept_name=user.dept_name,
                client_id=client.client_id if client else None,
                client_key=client.client_key if client else None,
                device_type=client.device_type if client else None,
                issued_at=now,
                expires_at=now + self._access_ttl,
                refresh_digest=refresh_digest,
            ),
            refresh_digest=refresh_digest,
            record=RefreshRecord(
                user_id=user.id,
                tenant_id=user.tenant_id,
                client_id=client.client_id if client else None,
                client_key=client.client_key if client else None,
                device_type=client.device_type if client else None,
                access_digest=access_digest,
            ),
        )
        return LoginTokenResponse(
            token=access,
            refresh_token=refresh,
            expires_in=int(self._access_ttl.total_seconds()),
            refresh_expires_in=int(self._tokens.refresh_ttl.total_seconds()),
        )
