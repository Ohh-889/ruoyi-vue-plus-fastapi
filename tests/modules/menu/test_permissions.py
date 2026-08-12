"""菜单接口的两道门：权限码，以及角色。

菜单是全平台共用的那一份，所以 RuoYi 在权限点之外还卡了角色 —— 改菜单只有超管能做，看菜单
放开到租户管理员。两道门要分开验：只验一道的话，另一道漏挂了测试仍然全绿。

不需要 service 替身：拦在依赖里，端点根本不会执行。
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.menu.constants import MenuPerm
from app.modules.role.constants import SUPER_ADMIN_ROLE_KEY, TENANT_ADMIN_ROLE_KEY
from tests.conftest import grant

# 每条接口和它要求的码。和 RuoYi SysMenuController 上的 @SaCheckPermission 逐条对齐。
ENDPOINTS = [
    ("GET", "/list", MenuPerm.LIST),
    ("GET", "/treeselect", MenuPerm.QUERY),
    ("GET", "/roleMenuTreeselect/1", MenuPerm.QUERY),
    ("GET", "/tenantPackageMenuTreeselect/1", MenuPerm.QUERY),
    ("GET", "/1", MenuPerm.QUERY),
    ("POST", "", MenuPerm.ADD),
    ("PUT", "", MenuPerm.EDIT),
    ("DELETE", "/cascade/1", MenuPerm.REMOVE),
    ("DELETE", "/1", MenuPerm.REMOVE),
]

# 只有超管进得去的那几条，和 RuoYi 的 @SaCheckRole(SUPER_ADMIN) 一一对应。
SUPER_ADMIN_ONLY = [
    ("GET", "/tenantPackageMenuTreeselect/1"),
    ("POST", ""),
    ("PUT", ""),
    ("DELETE", "/cascade/1"),
    ("DELETE", "/1"),
]


@pytest.fixture(autouse=True)
def _clean_overrides() -> Iterator[None]:
    yield

    app.dependency_overrides.clear()


@pytest.mark.parametrize(("method", "path", "required"), ENDPOINTS)
def test_an_endpoint_refuses_a_session_missing_exactly_its_own_code(
    client: TestClient, v1_prefix: str, method: str, path: str, required: MenuPerm
) -> None:
    """角色那道门给过，单独看权限码这一道。"""
    grant(
        *(code for code in MenuPerm if code is not required),
        roles=[SUPER_ADMIN_ROLE_KEY],
    )

    response = client.request(method, f"{v1_prefix}/system/menu{path}")

    assert response.status_code == 403, f"{method} {path} 没有卡住 {required}"
    assert response.json()["msg"] == "没有权限执行该操作"


@pytest.mark.parametrize(("method", "path"), SUPER_ADMIN_ONLY)
def test_a_tenant_admin_cannot_touch_the_menu_tree(
    client: TestClient, v1_prefix: str, method: str, path: str
) -> None:
    """权限码给全，角色只到租户管理员：改菜单会改到所有租户，这道门拦的就是他。"""
    grant(*MenuPerm, roles=[TENANT_ADMIN_ROLE_KEY])

    response = client.request(method, f"{v1_prefix}/system/menu{path}")

    assert response.status_code == 403, f"{method} {path} 放进了租户管理员"


def test_a_tenant_admin_can_still_read_the_menu_list(client: TestClient, v1_prefix: str) -> None:
    """他要照着菜单树给自己家的角色授权，看这一侧不能拦。"""
    grant(*MenuPerm, roles=[TENANT_ADMIN_ROLE_KEY])

    response = client.get(f"{v1_prefix}/system/menu/list")

    assert response.status_code != 403


def test_a_plain_role_holder_is_refused_even_with_every_code(
    client: TestClient, v1_prefix: str
) -> None:
    grant(*MenuPerm, roles=["ops"])

    response = client.get(f"{v1_prefix}/system/menu/list")

    assert response.status_code == 403


def test_the_router_table_only_needs_a_login(client: TestClient, v1_prefix: str) -> None:
    """每个人登录后都要拿自己的路由表，挂上门禁的话谁都进不了后台。"""
    grant("system:post:list")

    response = client.get(f"{v1_prefix}/system/menu/getRouters")

    assert response.status_code != 403


def test_an_anonymous_caller_is_turned_away(client: TestClient, v1_prefix: str) -> None:
    response = client.get(f"{v1_prefix}/system/menu/list")

    assert response.status_code == 401
