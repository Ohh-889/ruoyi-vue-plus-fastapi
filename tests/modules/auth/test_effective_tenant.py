"""超管切了动态租户之后，管理端那几条接口按哪个租户读写。

它们的 key 自己带租户段（会话索引、登录失败计数都在 `global:` 命名空间下，客户端不给这类
key 加租户段），租户是调用方传进去的参数，所以只有接口层传对了才会跟着切——ORM 那边由监听器
从上下文补条件，不受这一层影响，那部分在 test_data_scope.py。

用例只验"传进用例的是哪个租户"，用例本身怎么读 redis 是 test_online.py 和 test_lockout.py
的事。
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.operlog import set_recorder
from app.core.pagination import PageResult
from app.core.tenant import set_current_tenant_id
from app.modules.auth.api.v1.routes import router as auth_router
from app.modules.auth.dependencies import (
    get_auth_service,
    get_login_lockout,
    get_online_service,
)
from app.modules.auth.session import AuthSession
from app.modules.menu.constants import ALL_PERMISSIONS
from app.modules.tenant.dependencies import get_dynamic_tenant_service

# 会话里那家（登录时选的），和超管切过去那家。两个都出现在断言里，断言才说明得了问题
SESSION_TENANT = "000000"
SWITCHED_TENANT = "000007"


class _StubAuthService:
    async def resolve(self, token: str) -> AuthSession:
        now = datetime.now(UTC)
        return AuthSession(
            user_id=1,
            tenant_id=SESSION_TENANT,
            username="admin",
            nickname="Admin",
            dept_id=None,
            issued_at=now,
            expires_at=now + timedelta(minutes=30),
            refresh_digest="digest",
            # 管理端那几条卡 monitor:* 权限点，这里验的不是谁进得来，直接给通配符
            permissions=[ALL_PERMISSIONS],
        )


class _StubDynamicTenantService:
    """当作这个人已经调过 `/system/tenant/dynamic/{tenantId}` 切到别家了。"""

    async def effective_tenant_id(self, *, user_id: int, session_tenant_id: str) -> str:
        return SWITCHED_TENANT


class _RecordingOnlineService:
    """记下路由传进来的租户，不真的读 redis。"""

    def __init__(self) -> None:
        self.tenant_ids: list[str] = []

    async def list_tenant_devices(self, tenant_id, criteria, window):  # type: ignore[no-untyped-def]
        self.tenant_ids.append(tenant_id)
        return PageResult(records=[], total=0)

    async def list_user_devices(self, tenant_id: str, user_id: int) -> list[object]:
        self.tenant_ids.append(tenant_id)
        return []

    async def kick_session(self, tenant_id: str, sid: str) -> None:
        self.tenant_ids.append(tenant_id)

    async def kick_user(self, tenant_id: str, user_id: int) -> int:
        self.tenant_ids.append(tenant_id)
        return 0


class _RecordingLockout:
    def __init__(self) -> None:
        self.tenant_ids: list[str] = []

    async def unlock(self, tenant_id: str, identity: str) -> bool:
        self.tenant_ids.append(tenant_id)
        return True


@pytest.fixture(autouse=True)
def fresh_recorder() -> Iterator[None]:
    """强退和解锁标了 @oper_log，采集器的队列绑在创建它时那个事件循环上。"""
    set_recorder(None)
    yield
    set_recorder(None)


@pytest.fixture
def online() -> _RecordingOnlineService:
    return _RecordingOnlineService()


@pytest.fixture
def lockout() -> _RecordingLockout:
    return _RecordingLockout()


@pytest.fixture
def client(online: _RecordingOnlineService, lockout: _RecordingLockout) -> Iterator[TestClient]:
    app = FastAPI()
    app.include_router(auth_router)
    app.dependency_overrides[get_auth_service] = _StubAuthService
    app.dependency_overrides[get_dynamic_tenant_service] = _StubDynamicTenantService
    app.dependency_overrides[get_online_service] = lambda: online
    app.dependency_overrides[get_login_lockout] = lambda: lockout

    # 上一条用例可能在同一个线程里留下值
    set_current_tenant_id(None)

    with TestClient(app, headers={"Authorization": "Bearer good"}) as opened:
        yield opened


def test_the_online_list_follows_the_switched_tenant(
    client: TestClient, online: _RecordingOnlineService
) -> None:
    """切过去之后看到的是那家的在线会话。拿会话上那个租户的话，用户列表已经是别家的，
    这张表还是自己家的。"""
    response = client.get("/auth/online/all")

    assert response.status_code == 200
    assert online.tenant_ids == [SWITCHED_TENANT]


def test_kicking_a_session_follows_the_switched_tenant(
    client: TestClient, online: _RecordingOnlineService
) -> None:
    """sid 取自上面那张表，踢的必须是同一家，否则列表里每一行都踢不掉。"""
    client.delete("/auth/online/all/some-sid")

    assert online.tenant_ids == [SWITCHED_TENANT]


def test_listing_someone_elses_devices_follows_the_switched_tenant(
    client: TestClient, online: _RecordingOnlineService
) -> None:
    client.get("/auth/online/user/2")

    assert online.tenant_ids == [SWITCHED_TENANT]


def test_kicking_an_account_follows_the_switched_tenant(
    client: TestClient, online: _RecordingOnlineService
) -> None:
    client.delete("/auth/online/user/2")

    assert online.tenant_ids == [SWITCHED_TENANT]


def test_unlocking_an_account_follows_the_switched_tenant(
    client: TestClient, lockout: _RecordingLockout
) -> None:
    """两家撞上同名账号时最要命：抹掉自己家那条计数，目标账号还锁着，接口却回解锁成功。"""
    client.delete("/auth/lockout/admin")

    assert lockout.tenant_ids == [SWITCHED_TENANT]
