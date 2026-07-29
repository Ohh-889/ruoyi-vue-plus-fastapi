"""认证的用例编排。注册、登录、续签、登出的顺序和取舍都在这里。

本模块自己不碰任何表。用户和租户各自的规则留在各自的模块里，这一层只决定"先验什么、
再验什么"。令牌是本模块自己的东西，存取在 repository.py。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.modules.auth.constants import PASSWORD_GRANT_TYPE
from app.modules.auth.exceptions import (
    AccessTokenExpired,
    InvalidRefreshToken,
    NotAuthenticated,
    RegistrationDisabled,
    UnsupportedGrantType,
)
from app.modules.auth.repository import TokenRepository
from app.modules.auth.schemas import (
    LoginRequest,
    LoginTokenResponse,
    RegisterRequest,
    RegisterResponse,
)
from app.modules.auth.session import AuthSession, RefreshRecord, digest, new_token
from app.modules.captcha.service import CaptchaService
from app.modules.client.service import ClientService
from app.modules.tenant.service import TenantService
from app.modules.user.service import AuthenticatedUser, UserService


class AuthService:
    def __init__(
        self,
        users: UserService,
        tenants: TenantService,
        captcha: CaptchaService,
        clients: ClientService,
        tokens: TokenRepository,
        *,
        register_enabled: bool,
        access_ttl: timedelta,
    ) -> None:
        self._users = users
        self._tenants = tenants
        self._captcha = captcha
        self._clients = clients
        self._tokens = tokens
        self._register_enabled = register_enabled
        self._access_ttl = access_ttl

    async def login(
        self, request: LoginRequest, *, client_ip: str | None = None
    ) -> LoginTokenResponse:
        """账号密码登录，成功后签发一对令牌。

        校验顺序：授权类型 → 验证码 → 客户端 → 租户 → 账号密码。授权类型不碰任何 IO，
        放在最前面还能省下用户手里那张验证码；验证码最便宜，又正是用来挡批量重试的，放在
        查库之前；账号密码放最后，前面任何一步失败都不该泄漏"这个账号存不存在"。
        """
        if request.grant_type != PASSWORD_GRANT_TYPE:
            raise UnsupportedGrantType(request.grant_type)

        if self._captcha.enabled:
            # 开着验证码却没传，落到 verify 里就是查不到答案，报"验证码已失效"
            await self._captcha.verify(request.uuid or "", request.code or "")

        # 客户端在租户之前：一个没登记或者被停掉的端，不该拿登录接口去试租户和账号存不存在
        await self._clients.ensure_grant_allowed(request.client_id, request.grant_type)
        await self._tenants.ensure_usable(request.tenant_id)
        user = await self._users.authenticate(
            tenant_id=request.tenant_id,
            username=request.username,
            password=request.password,
        )

        # 先记登录信息再发令牌。反过来的话，这一步失败会让接口返回 500，而令牌已经写进
        # redis 了，前端没收到也就不会用，那条会话要挂到过期才消失。
        await self._users.record_login(user.id, client_ip)
        return await self._issue(user)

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

        await self._tokens.delete_access(record.access_digest)
        await self._tenants.ensure_usable(record.tenant_id)
        user = await self._users.get_active(record.user_id)

        return await self._issue(user)

    async def logout(self, token: str) -> None:
        """登出，把这次登录的两张令牌一起删掉。

        令牌已经失效时不报错。报错的话，"点登出 → 网络超时 → 再点一次"会弹一个红框，
        而这次登出其实是成功的。
        """
        session = await self._tokens.take(digest(token))
        if session is not None:
            await self._tokens.delete_refresh(session.refresh_digest)

    async def resolve(self, token: str) -> AuthSession:
        """校验访问令牌，返回它背后的登录会话。每个需要登录的接口都会走这里。

        "不认识"和"过期了"分成两个异常，因为前端要按这两种走完全不同的路：一个跳登录页，
        一个自动续签后重放。会话记录之所以能撑到过期之后还查得到，见 repository.save。
        """
        session = await self._tokens.load(digest(token))
        if session is None:
            raise NotAuthenticated("访问令牌不存在或已失效")
        if session.is_expired(datetime.now(UTC)):
            raise AccessTokenExpired("访问令牌已过期")
        return session

    async def _issue(self, user: AuthenticatedUser) -> LoginTokenResponse:
        """签发一对令牌。登录和续签共用，两条路发出来的东西必须完全一样。"""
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
                issued_at=now,
                expires_at=now + self._access_ttl,
                refresh_digest=refresh_digest,
            ),
            refresh_digest=refresh_digest,
            record=RefreshRecord(
                user_id=user.id,
                tenant_id=user.tenant_id,
                access_digest=access_digest,
            ),
        )
        return LoginTokenResponse(
            token=access,
            refresh_token=refresh,
            expires_in=int(self._access_ttl.total_seconds()),
            refresh_expires_in=int(self._tokens.refresh_ttl.total_seconds()),
        )

    async def register(self, request: RegisterRequest) -> RegisterResponse:
        """自助注册。

        校验顺序是有意的：先看开关，再验验证码，最后才查库。反过来的话，一个关着注册的
        部署仍然会为每个匿名请求跑几条 SQL。

        验证码验过就作废了，后面任何一步失败，用户都得换一张新图重来。这是"一张验证码只能
        用一次"的直接后果，不是缺陷。
        """
        if not self._register_enabled:
            raise RegistrationDisabled()

        if self._captcha.enabled:
            # 开着验证码却没传，落到 verify 里就是查不到答案，报"验证码已失效"
            await self._captcha.verify(request.uuid or "", request.code or "")

        used = await self._users.count_in_tenant(request.tenant_id)
        await self._tenants.ensure_can_accept_new_user(request.tenant_id, used)

        user_id = await self._users.create(
            tenant_id=request.tenant_id,
            username=request.username,
            password=request.password,
        )
        return RegisterResponse(user_id=user_id, username=request.username)
