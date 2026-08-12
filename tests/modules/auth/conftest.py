"""认证模块测试用的替身和 fixture。

用户、租户、验证码、客户端、邮箱验证码五个 service 用替身，靠鸭子类型顶上。代价是静态检查
看不出它们能不能替，好处是不用为了构造一个 UserService 先造出会话和仓储。

策略不用替身，`make_service` 拿这些替身装出真的 `PasswordLogin` / `EmailLogin`：策略本身
只有几行编排，换成替身就等于把要测的东西测掉了。同理 `LoginJournal` 也是真的，替身只到
`LoginInfoService` 为止——"写日志失败不影响登录"这条规则就在 journal 里。

令牌仓储不用替身，直接跑在 fakeredis 上。它是本模块自己的东西，"一张刷新令牌只能用一次"
这类规则正是靠 GETDEL 实现的，换成内存字典就等于没测。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from datetime import timedelta
from typing import Any

import pytest
from fakeredis import FakeAsyncRedis, FakeServer
from fastapi.testclient import TestClient

from app.main import app
from app.modules.auth.constants import GrantType
from app.modules.auth.dependencies import (
    get_auth_service,
    get_email_login,
    get_online_service,
    get_registration_service,
    get_sms_login,
)
from app.modules.auth.journal import LoginJournal
from app.modules.auth.lockout import LoginLockout
from app.modules.auth.online import OnlineService
from app.modules.auth.registration import RegistrationService
from app.modules.auth.repository import TokenRepository
from app.modules.auth.service import AuthService
from app.modules.auth.strategies import EmailLogin, LoginStrategy, PasswordLogin, SmsLogin
from app.modules.client.service import AuthorizedClient
from app.modules.config.constants import REGISTER_USER_KEY
from app.modules.logininfor.service import LoginAttempt
from app.modules.permission.service import Authority
from app.modules.role.service import RoleDataScope
from app.modules.tenant.dto import TenantChoices
from app.modules.user.service import AuthenticatedUser
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis
from tests.modules.config.conftest import FakeConfigService

# 用例默认拿到的那个账号
ALICE = AuthenticatedUser(
    id=42, tenant_id="000000", username="alice", nickname="爱丽丝", dept_name="研发部"
)

# 登录请求默认带的客户端。替身不查库，值本身不重要，只要每处用的是同一个。
PC_CLIENT_ID = "e5cd7e4891bf95d1d19206ce24a7b32e"

# 邮箱登录用例默认用的地址
ALICE_EMAIL = "alice@example.com"

# 手机验证码登录用例默认用的号码
ALICE_PHONE = "13800138000"

# 连错几次锁多久。和 app/config.py 的默认值一致，用例要别的档位自己传。
MAX_LOGIN_ATTEMPTS = 5
LOCK_TTL = timedelta(minutes=10)


class FakeUserService:
    def __init__(
        self,
        *,
        user_count: int = 0,
        new_user_id: int = 42,
        user: AuthenticatedUser = ALICE,
        user_id: int = ALICE.id,
        credentials_error: Exception | None = None,
        get_active_error: Exception | None = None,
        by_email_error: Exception | None = None,
        has_email: bool = True,
        by_phone_error: Exception | None = None,
        has_phone: bool = True,
        super_admin_error: Exception | None = None,
        super_admin: bool = False,
    ) -> None:
        self.user_count = user_count
        self.new_user_id = new_user_id
        self.user = user
        self.user_id = user_id
        self.credentials_error = credentials_error
        self.get_active_error = get_active_error
        self.by_email_error = by_email_error
        self.has_email = has_email
        self.by_phone_error = by_phone_error
        self.has_phone = has_phone
        self.super_admin_error = super_admin_error
        self.super_admin = super_admin
        self.admin_checks: list[int] = []
        self.counted: list[str] = []
        self.created: list[dict[str, str]] = []
        self.verified: list[dict[str, str]] = []
        self.fetched: list[int] = []
        self.logins: list[tuple[int, str | None]] = []
        self.by_email: list[tuple[str, str]] = []
        self.existence_checks: list[tuple[str, str]] = []
        self.by_phone: list[tuple[str, str]] = []
        self.phone_checks: list[tuple[str, str]] = []

    async def count_in_tenant(self, tenant_id: str) -> int:
        self.counted.append(tenant_id)
        return self.user_count

    async def register(self, *, tenant_id: str, username: str, password: str) -> int:
        self.created.append({"tenant_id": tenant_id, "username": username, "password": password})
        return self.new_user_id

    async def verify_credentials(self, *, tenant_id: str, username: str, password: str) -> int:
        self.verified.append({"tenant_id": tenant_id, "username": username, "password": password})
        if self.credentials_error is not None:
            raise self.credentials_error
        return self.user_id

    async def get_active(self, user_id: int) -> AuthenticatedUser:
        self.fetched.append(user_id)
        if self.get_active_error is not None:
            raise self.get_active_error
        return self.user

    async def get_active_by_email(self, tenant_id: str, email: str) -> AuthenticatedUser:
        self.by_email.append((tenant_id, email))
        if self.by_email_error is not None:
            raise self.by_email_error
        return self.user

    async def email_exists(self, tenant_id: str, email: str) -> bool:
        self.existence_checks.append((tenant_id, email))
        return self.has_email

    async def get_active_by_phone(self, tenant_id: str, phone: str) -> AuthenticatedUser:
        self.by_phone.append((tenant_id, phone))
        if self.by_phone_error is not None:
            raise self.by_phone_error
        return self.user

    async def phone_exists(self, tenant_id: str, phone: str) -> bool:
        self.phone_checks.append((tenant_id, phone))
        return self.has_phone

    async def record_login(self, user_id: int, ip: str | None) -> None:
        self.logins.append((user_id, ip))

    async def ensure_super_admin(self, user_id: int) -> None:
        self.admin_checks.append(user_id)
        if self.super_admin_error is not None:
            raise self.super_admin_error

    async def is_super_admin(self, user_id: int) -> bool:
        self.admin_checks.append(user_id)
        return self.super_admin


class FakeTenantService:
    def __init__(
        self, error: Exception | None = None, *, choices: TenantChoices | None = None
    ) -> None:
        self.error = error
        self.choices = choices if choices is not None else TenantChoices(enabled=False, options=[])
        self.calls: list[tuple[str, int]] = []
        self.checked: list[str] = []
        self.listed: list[tuple[str | None, bool]] = []

    async def ensure_can_accept_new_user(self, tenant_id: str, current_user_count: int) -> None:
        self.calls.append((tenant_id, current_user_count))
        if self.error is not None:
            raise self.error

    async def ensure_usable(self, tenant_id: str) -> None:
        self.checked.append(tenant_id)
        if self.error is not None:
            raise self.error

    async def list_choices(self, *, host: str | None, unrestricted: bool) -> TenantChoices:
        self.listed.append((host, unrestricted))
        return self.choices


class FakeCaptchaService:
    def __init__(self, *, enabled: bool = True, error: Exception | None = None) -> None:
        self._enabled = enabled
        self.error = error
        self.calls: list[tuple[str, str]] = []

    @property
    def enabled(self) -> bool:
        return self._enabled

    async def verify(self, challenge_id: str, submitted: str) -> None:
        self.calls.append((challenge_id, submitted))
        if self.error is not None:
            raise self.error


class FakeEmailCodeService:
    def __init__(
        self, *, send_error: Exception | None = None, verify_error: Exception | None = None
    ) -> None:
        self.send_error = send_error
        self.verify_error = verify_error
        self.sent: list[str] = []
        self.verified: list[tuple[str, str]] = []

    async def send(self, email: str) -> None:
        self.sent.append(email)
        if self.send_error is not None:
            raise self.send_error

    async def verify(self, email: str, submitted: str) -> None:
        self.verified.append((email, submitted))
        if self.verify_error is not None:
            raise self.verify_error


class FakeSmsCodeService:
    def __init__(
        self, *, send_error: Exception | None = None, verify_error: Exception | None = None
    ) -> None:
        self.send_error = send_error
        self.verify_error = verify_error
        self.sent: list[str] = []
        self.verified: list[tuple[str, str]] = []

    async def send(self, phone: str) -> None:
        self.sent.append(phone)
        if self.send_error is not None:
            raise self.send_error

    async def verify(self, phone: str, submitted: str) -> None:
        self.verified.append((phone, submitted))
        if self.verify_error is not None:
            raise self.verify_error


class FakeClientService:
    """默认这个端配的两个时长和全局配置一致，也就是 `sys_client` 种子里的 1800 秒 / 7 天。

    `None` 在 `AuthorizedClient` 上的意思是"这个端配的就是不限"，不是"没配"，所以要测按端
    配时长的用例自己传值进来，别指望默认值。
    """

    def __init__(
        self,
        error: Exception | None = None,
        *,
        device_type: str = "pc",
        access_ttl: timedelta | None = timedelta(minutes=30),
        session_ttl: timedelta | None = timedelta(days=7),
    ) -> None:
        self.error = error
        self.device_type = device_type
        self.access_ttl = access_ttl
        self.session_ttl = session_ttl
        self.calls: list[tuple[str, str]] = []

    async def ensure_grant_allowed(self, client_id: str, grant_type: str) -> AuthorizedClient:
        self.calls.append((client_id, grant_type))
        if self.error is not None:
            raise self.error
        return AuthorizedClient(
            client_id=client_id,
            client_key=self.device_type,
            device_type=self.device_type,
            access_ttl=self.access_ttl,
            session_ttl=self.session_ttl,
        )


class FakeLoginInfoService:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.recorded: list[LoginAttempt] = []

    async def record(self, attempt: LoginAttempt) -> None:
        self.recorded.append(attempt)
        if self.error is not None:
            raise self.error


class FakePermissionService:
    """签发令牌时算授权的那一步。默认给一组空授权，测登录流程的用例不用关心权限。"""

    def __init__(
        self,
        permissions: list[str] | None = None,
        roles: list[str] | None = None,
        data_scopes: list[RoleDataScope] | None = None,
    ):
        self.permissions = permissions if permissions is not None else []
        self.roles = roles if roles is not None else []
        # 默认一个角色都不挂，等于不受数据权限限制，登录流程的用例不用关心它
        self.data_scopes = data_scopes if data_scopes is not None else []
        self.calls: list[int] = []

    async def authority_of(self, user_id: int) -> Authority:
        self.calls.append(user_id)
        return Authority(
            permissions=list(self.permissions),
            roles=list(self.roles),
            data_scopes=list(self.data_scopes),
        )


@pytest.fixture
def users() -> FakeUserService:
    return FakeUserService()


@pytest.fixture
def tenants() -> FakeTenantService:
    return FakeTenantService()


@pytest.fixture
def captcha() -> FakeCaptchaService:
    return FakeCaptchaService(enabled=False)


@pytest.fixture
def clients() -> FakeClientService:
    return FakeClientService()


@pytest.fixture
def codes() -> FakeEmailCodeService:
    return FakeEmailCodeService()


@pytest.fixture
def sms_codes() -> FakeSmsCodeService:
    return FakeSmsCodeService()


@pytest.fixture
def login_logs() -> FakeLoginInfoService:
    return FakeLoginInfoService()


@pytest.fixture
def server() -> FakeServer:
    return FakeServer()


@pytest.fixture
async def redis(server: FakeServer) -> AsyncIterator[FakePrefixedRedis]:
    client = FakePrefixedRedis(server=server, key_prefix=PREFIX, decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
def tokens(redis: FakePrefixedRedis) -> TokenRepository:
    return TokenRepository(redis, refresh_ttl=timedelta(days=7), access_ttl=timedelta(minutes=30))


@pytest.fixture
def lockout(redis: FakePrefixedRedis) -> LoginLockout:
    """跑在 fakeredis 上，不用替身：计数和过期正是这块要测的东西。"""
    return LoginLockout(redis, max_attempts=MAX_LOGIN_ATTEMPTS, lock_ttl=LOCK_TTL)


def a_lockout() -> LoginLockout:
    """给自己单开一个 fakeredis：不传 lockout 的用例互不干扰，前一个用例的失败次数带不过来。"""
    redis = FakePrefixedRedis(server=FakeServer(), key_prefix=PREFIX, decode_responses=True)
    return LoginLockout(redis, max_attempts=MAX_LOGIN_ATTEMPTS, lock_ttl=LOCK_TTL)


def a_journal(login_logs: FakeLoginInfoService | None = None) -> LoginJournal:
    return LoginJournal(login_logs if login_logs is not None else FakeLoginInfoService())  # type: ignore[arg-type]


def make_email_login(
    users: FakeUserService,
    codes: FakeEmailCodeService | None = None,
    lockout: LoginLockout | None = None,
) -> EmailLogin:
    return EmailLogin(
        users,  # type: ignore[arg-type]
        codes if codes is not None else FakeEmailCodeService(),  # type: ignore[arg-type]
        lockout if lockout is not None else a_lockout(),
    )


def make_sms_login(
    users: FakeUserService,
    codes: FakeSmsCodeService | None = None,
    lockout: LoginLockout | None = None,
) -> SmsLogin:
    return SmsLogin(
        users,  # type: ignore[arg-type]
        codes if codes is not None else FakeSmsCodeService(),  # type: ignore[arg-type]
        lockout if lockout is not None else a_lockout(),
    )


def make_service(
    users: FakeUserService,
    tenants: FakeTenantService,
    captcha: FakeCaptchaService,
    tokens: TokenRepository,
    *,
    clients: FakeClientService | None = None,
    codes: FakeEmailCodeService | None = None,
    sms_codes: FakeSmsCodeService | None = None,
    login_logs: FakeLoginInfoService | None = None,
    lockout: LoginLockout | None = None,
    permissions: FakePermissionService | None = None,
    access_ttl: timedelta = timedelta(minutes=30),
    max_devices: int = 0,
    exclusive_device_type: bool = False,
    track_last_seen: bool = True,
) -> AuthService:
    """用例要哪一档配置就传哪一个，其余留默认。

    策略是真的，用上面这些替身装出来 —— 换成替身就没人验"密码登录到底验不验验证码"了。
    """
    lockout = lockout if lockout is not None else a_lockout()
    strategies: dict[GrantType, LoginStrategy[Any]] = {
        GrantType.PASSWORD: PasswordLogin(users, captcha, lockout),  # type: ignore[arg-type]
        GrantType.EMAIL: make_email_login(users, codes, lockout),
        GrantType.SMS: make_sms_login(users, sms_codes, lockout),
    }
    return AuthService(
        users,  # type: ignore[arg-type]
        tenants,  # type: ignore[arg-type]
        # 没指定端时，让它配的短令牌时长和传进来的全局值一致：签发真正用的是端上那个，
        # 两边不一致的话，调 access_ttl 的用例会发现自己调了个不生效的参数。
        clients if clients is not None else FakeClientService(access_ttl=access_ttl),  # type: ignore[arg-type]
        a_journal(login_logs),
        tokens,
        strategies,
        permissions if permissions is not None else FakePermissionService(),  # type: ignore[arg-type]
        access_ttl=access_ttl,
        max_devices=max_devices,
        exclusive_device_type=exclusive_device_type,
        track_last_seen=track_last_seen,
    )


def make_registration_service(
    users: FakeUserService,
    tenants: FakeTenantService,
    captcha: FakeCaptchaService,
    *,
    login_logs: FakeLoginInfoService | None = None,
    register_enabled: bool = True,
    configs: FakeConfigService | None = None,
    register_enabled_default: bool = False,
) -> RegistrationService:
    """注册用例不碰令牌，所以这里不用 tokens，也就不用 fakeredis。

    `register_enabled` 是"参数表里配着开还是关"这条常路。表里根本没有这个键名的那条路自己
    传 `configs=FakeConfigService()`，那时生效的是 `register_enabled_default`。
    """
    if configs is None:
        configs = FakeConfigService({REGISTER_USER_KEY: "true" if register_enabled else "false"})
    return RegistrationService(
        users,  # type: ignore[arg-type]
        tenants,  # type: ignore[arg-type]
        captcha,  # type: ignore[arg-type]
        a_journal(login_logs),
        configs,
        register_enabled_default=register_enabled_default,
    )


@pytest.fixture
def service(
    users: FakeUserService,
    tenants: FakeTenantService,
    captcha: FakeCaptchaService,
    clients: FakeClientService,
    codes: FakeEmailCodeService,
    sms_codes: FakeSmsCodeService,
    login_logs: FakeLoginInfoService,
    lockout: LoginLockout,
    tokens: TokenRepository,
) -> AuthService:
    """默认关着验证码、客户端一律放行、邮箱和短信验证码一律通过。"""
    return make_service(
        users,
        tenants,
        captcha,
        tokens,
        clients=clients,
        codes=codes,
        sms_codes=sms_codes,
        login_logs=login_logs,
        lockout=lockout,
    )


@pytest.fixture
def online(tokens: TokenRepository) -> OnlineService:
    """在线列表和强退。和 `service` 共用同一个令牌仓储，两边看到的是同一批设备。"""
    return OnlineService(tokens)


@pytest.fixture
def registration(
    users: FakeUserService,
    tenants: FakeTenantService,
    captcha: FakeCaptchaService,
    login_logs: FakeLoginInfoService,
) -> RegistrationService:
    """默认开着注册、关着验证码。"""
    return make_registration_service(users, tenants, captcha, login_logs=login_logs)


@pytest.fixture
def email_login(
    users: FakeUserService, codes: FakeEmailCodeService, lockout: LoginLockout
) -> EmailLogin:
    return make_email_login(users, codes, lockout)


@pytest.fixture
def sms_login(
    users: FakeUserService, sms_codes: FakeSmsCodeService, lockout: LoginLockout
) -> SmsLogin:
    return make_sms_login(users, sms_codes, lockout)


@pytest.fixture
def auth_client(
    client: TestClient,
    service: AuthService,
    online: OnlineService,
    registration: RegistrationService,
    email_login: EmailLogin,
    sms_login: SmsLogin,
) -> Iterator[TestClient]:
    app.dependency_overrides[get_auth_service] = lambda: service
    app.dependency_overrides[get_online_service] = lambda: online
    app.dependency_overrides[get_registration_service] = lambda: registration
    app.dependency_overrides[get_email_login] = lambda: email_login
    app.dependency_overrides[get_sms_login] = lambda: sms_login
    yield client
    app.dependency_overrides.clear()


@pytest.fixture
async def raw(server: FakeServer) -> AsyncIterator[FakeAsyncRedis]:
    """连同一个 fakeredis 的裸客户端，用来断言真实落库的 key 和 TTL。"""
    client = FakeAsyncRedis(server=server, decode_responses=True)
    yield client
    await client.aclose()
