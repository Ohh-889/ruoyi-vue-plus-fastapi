from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta

import pytest
from fakeredis import FakeServer
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.config import get_settings
from app.core.data_scope import set_current_data_scope
from app.core.sensitive import set_guard
from app.infra.db import Base
from app.infra.redis import set_redis_client
from app.main import app
from app.modules.auth.dependencies import _sensitive_guard, get_current_session
from app.modules.auth.session import AuthSession
from app.modules.menu.constants import ALL_PERMISSIONS
from app.modules.role.constants import SUPER_ADMIN_ROLE_KEY
from tests.crypto_keys import KeyPair, app_key_pair
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis


def a_session(
    *,
    permissions: Sequence[str] = (ALL_PERMISSIONS,),
    roles: Sequence[str] = (SUPER_ADMIN_ROLE_KEY,),
    user_id: int = 1,
) -> AuthSession:
    """一条带授权的会话。默认是超管，路由测试不用为了过权限门禁写一串码。

    授权是签发令牌时算好存进会话的，所以测权限只要摆出这个对象，不用真的去查菜单表。
    """
    now = datetime.now(UTC)
    return AuthSession(
        user_id=user_id,
        tenant_id="000000",
        username="alice",
        nickname="爱丽丝",
        issued_at=now,
        expires_at=now + timedelta(minutes=30),
        refresh_digest="refresh",
        permissions=list(permissions),
        roles=list(roles),
    )


def grant(*permissions: str, roles: Sequence[str] = (), user_id: int = 1) -> None:
    """让接下来的请求带上这些授权。不传就是超管，什么都过得去。

    覆盖的是 `get_current_session`：`require_perm` 读的就是它的返回值。记得在用例收尾时
    把 override 清掉，不然会漏到下一个用例。
    """
    session = (
        a_session(permissions=permissions, roles=roles, user_id=user_id)
        if permissions or roles
        else a_session(user_id=user_id)
    )

    async def resolve() -> AuthSession:
        # 覆盖掉 get_current_session 等于跳过了 _enter_data_scope，脱敏的判定函数要在这里
        # 补上。不补的话响应里那些字段一律是掩码，跟这个人有没有权限没关系，接口测试就永远
        # 测不出授权差异。
        #
        # 必须是 async：同步依赖被 FastAPI 丢进线程池跑，在那里 set 的 ContextVar 回不到
        # 主协程，序列化时读到的还是空的。
        set_guard(_sensitive_guard(session))
        # 同理，数据权限也要在这里落定。这些用例摆的是一个不受限的会话，不显式设成 None 的话
        # 上下文里留着的是前一个用例的范围——真链路那几条接口测试会在这条链上留下值。
        set_current_data_scope(None)
        return session

    app.dependency_overrides[get_current_session] = resolve


@pytest.fixture(scope="session", autouse=True)
def app_database(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """未替换的请求依赖和操作日志也只能访问本次测试的临时库。"""
    # 多个 TestClient 会反复重建连接池。文件库能跨越这些 lifespan，内存库在关池后会丢表。
    path = tmp_path_factory.mktemp("app") / "test.sqlite3"
    engine = create_engine(f"sqlite:///{path}")
    try:
        Base.metadata.create_all(engine)
    finally:
        engine.dispose()
    with pytest.MonkeyPatch.context() as patch:
        # 路由在收集时已经持有配置对象。清缓存会让它和用例读到两份配置。
        # 部分配置测试会重新加载 Settings，环境变量也要指向同一个临时库。
        url = f"sqlite+aiosqlite:///{path}"
        patch.setenv("DATABASE_URL", url)
        patch.setattr(get_settings(), "database_url", url)
        yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def app_redis() -> Iterator[FakePrefixedRedis]:
    """共用那个 app 的接口测试跑在 fakeredis 上，一个用例一台。

    登录、发码、取图那几条路由挂了限流依赖，它走 `get_redis_client()` 拿全局客户端，
    换不掉的话接口测试会去连本机 redis。每个用例一台新的，前一个用例攒下的限流计数带不过来
    —— 共用一台的话，第 11 次登录是哪个用例发的取决于收集顺序。
    """
    fake = FakePrefixedRedis(server=FakeServer(), key_prefix=PREFIX, decode_responses=True)
    set_redis_client(fake)
    yield fake
    set_redis_client(None)


@pytest.fixture(scope="session")
def key_pair() -> KeyPair:
    """应用配的那对密钥，根 conftest 已经把私钥灌进环境变量了。"""
    return app_key_pair()


@pytest.fixture(scope="session")
def client() -> Iterator[TestClient]:
    # 用上下文管理器才会跑 lifespan，redis 客户端是懒连接，不需要真的起一个 redis
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def v1_prefix() -> str:
    return f"{get_settings().api_prefix}/v1"
