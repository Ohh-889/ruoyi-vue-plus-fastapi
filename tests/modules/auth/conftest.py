"""认证模块测试用的替身和 fixture。

用户、租户、验证码、客户端四个 service 用替身，靠鸭子类型顶上。代价是静态检查看不出它们
能不能替，好处是不用为了构造一个 UserService 先造出会话和仓储。

令牌仓储不用替身，直接跑在 fakeredis 上。它是本模块自己的东西，"一张刷新令牌只能用一次"
这类规则正是靠 GETDEL 实现的，换成内存字典就等于没测。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from datetime import timedelta

import pytest
from fakeredis import FakeAsyncRedis, FakeServer
from fastapi.testclient import TestClient

from app.main import app
from app.modules.auth.dependencies import get_auth_service
from app.modules.auth.repository import TokenRepository
from app.modules.auth.service import AuthService
from app.modules.user.service import AuthenticatedUser
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis

# 用例默认拿到的那个账号
ALICE = AuthenticatedUser(id=42, tenant_id="000000", username="alice", nickname="爱丽丝")

# 登录请求默认带的客户端。替身不查库，值本身不重要，只要每处用的是同一个。
PC_CLIENT_ID = "e5cd7e4891bf95d1d19206ce24a7b32e"


class FakeUserService:
    def __init__(
        self,
        *,
        user_count: int = 0,
        new_user_id: int = 42,
        user: AuthenticatedUser = ALICE,
        authenticate_error: Exception | None = None,
        get_active_error: Exception | None = None,
    ) -> None:
        self.user_count = user_count
        self.new_user_id = new_user_id
        self.user = user
        self.authenticate_error = authenticate_error
        self.get_active_error = get_active_error
        self.counted: list[str] = []
        self.created: list[dict[str, str]] = []
        self.authenticated: list[dict[str, str]] = []
        self.fetched: list[int] = []
        self.logins: list[tuple[int, str | None]] = []

    async def count_in_tenant(self, tenant_id: str) -> int:
        self.counted.append(tenant_id)
        return self.user_count

    async def create(self, *, tenant_id: str, username: str, password: str) -> int:
        self.created.append({"tenant_id": tenant_id, "username": username, "password": password})
        return self.new_user_id

    async def authenticate(
        self, *, tenant_id: str, username: str, password: str
    ) -> AuthenticatedUser:
        self.authenticated.append(
            {"tenant_id": tenant_id, "username": username, "password": password}
        )
        if self.authenticate_error is not None:
            raise self.authenticate_error
        return self.user

    async def get_active(self, user_id: int) -> AuthenticatedUser:
        self.fetched.append(user_id)
        if self.get_active_error is not None:
            raise self.get_active_error
        return self.user

    async def record_login(self, user_id: int, ip: str | None) -> None:
        self.logins.append((user_id, ip))


class FakeTenantService:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[str, int]] = []
        self.checked: list[str] = []

    async def ensure_can_accept_new_user(self, tenant_id: str, current_user_count: int) -> None:
        self.calls.append((tenant_id, current_user_count))
        if self.error is not None:
            raise self.error

    async def ensure_usable(self, tenant_id: str) -> None:
        self.checked.append(tenant_id)
        if self.error is not None:
            raise self.error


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


class FakeClientService:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[str, str]] = []

    async def ensure_grant_allowed(self, client_id: str, grant_type: str) -> None:
        self.calls.append((client_id, grant_type))
        if self.error is not None:
            raise self.error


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
def server() -> FakeServer:
    return FakeServer()


@pytest.fixture
async def redis(server: FakeServer) -> AsyncIterator[FakePrefixedRedis]:
    client = FakePrefixedRedis(server=server, key_prefix=PREFIX, decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
def tokens(redis: FakePrefixedRedis) -> TokenRepository:
    return TokenRepository(redis, refresh_ttl=timedelta(days=7))


def make_service(
    users: FakeUserService,
    tenants: FakeTenantService,
    captcha: FakeCaptchaService,
    tokens: TokenRepository,
    *,
    clients: FakeClientService | None = None,
    register_enabled: bool = True,
    access_ttl: timedelta = timedelta(minutes=30),
) -> AuthService:
    """用例要哪一档配置就传哪一个，其余留默认。"""
    return AuthService(
        users,  # type: ignore[arg-type]
        tenants,  # type: ignore[arg-type]
        captcha,  # type: ignore[arg-type]
        clients if clients is not None else FakeClientService(),  # type: ignore[arg-type]
        tokens,
        register_enabled=register_enabled,
        access_ttl=access_ttl,
    )


@pytest.fixture
def service(
    users: FakeUserService,
    tenants: FakeTenantService,
    captcha: FakeCaptchaService,
    clients: FakeClientService,
    tokens: TokenRepository,
) -> AuthService:
    """默认开着注册、关着验证码、客户端一律放行。"""
    return make_service(users, tenants, captcha, tokens, clients=clients)


@pytest.fixture
def auth_client(client: TestClient, service: AuthService) -> Iterator[TestClient]:
    app.dependency_overrides[get_auth_service] = lambda: service
    yield client
    app.dependency_overrides.clear()


@pytest.fixture
async def raw(server: FakeServer) -> AsyncIterator[FakeAsyncRedis]:
    """连同一个 fakeredis 的裸客户端，用来断言真实落库的 key 和 TTL。"""
    client = FakeAsyncRedis(server=server, decode_responses=True)
    yield client
    await client.aclose()
