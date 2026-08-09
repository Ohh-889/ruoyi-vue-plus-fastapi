from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.modules.auth.dependencies import get_current_session
from app.modules.auth.session import AuthSession
from app.modules.menu.constants import ALL_PERMISSIONS
from app.modules.role.constants import SUPER_ADMIN_ROLE_KEY
from tests.crypto_keys import KeyPair, app_key_pair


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
    app.dependency_overrides[get_current_session] = lambda: session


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
