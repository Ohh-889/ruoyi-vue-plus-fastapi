"""装配的冒烟测试：真的走一遍 HTTP → menu → role/user/tenant → sqlite。

test_router.py 把整个 service 换成了替身，test_service.py 自己 new 出对象，两边都验不到
api/deps.py 那几根线：少接一个、或者跨模块那步接错了 service，它们照样全绿。

只有认证被换掉（不起 redis），超管判定、授权查询、删菜单连带解绑都走真实实现。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base, session_scope
from app.main import app
from app.modules.auth.dependencies import get_current_session
from app.modules.auth.session import AuthSession
from app.modules.menu.constants import ALL_PERMISSIONS, MenuType
from app.modules.role.constants import SUPER_ADMIN_ROLE_KEY
from app.modules.menu.models import Menu
from app.modules.role.models import Role, RoleMenu
from app.modules.user.constants import SUPER_ADMIN_ID
from app.modules.user.models import User, UserRole

NORMAL_USER_ID = 7


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """文件库而不是 :memory:。

    请求跑在 TestClient 自己的事件循环里，内存库的连接一还回去数据就没了，也没法从外面读
    出来断言。建表和铺数据用同步引擎，免得在两个事件循环之间传连接。
    """
    path = tmp_path / "menu-wiring.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(
            [
                User(id=SUPER_ADMIN_ID, tenant_id=DEFAULT_TENANT_ID, username="admin"),
                User(id=NORMAL_USER_ID, tenant_id=DEFAULT_TENANT_ID, username="alice"),
                Menu(
                    id=1,
                    parent_id=0,
                    menu_name="系统管理",
                    menu_type=MenuType.DIRECTORY,
                    path="system",
                    order_num=1,
                ),
                Menu(
                    id=100,
                    parent_id=1,
                    menu_name="用户管理",
                    menu_type=MenuType.MENU,
                    path="user",
                    component="system/user/index",
                    order_num=1,
                ),
                Role(
                    id=2,
                    tenant_id=DEFAULT_TENANT_ID,
                    role_name="普通角色",
                    role_key="common",
                    role_sort=2,
                ),
                RoleMenu(role_id=2, menu_id=1),
                RoleMenu(role_id=2, menu_id=100),
                UserRole(user_id=NORMAL_USER_ID, role_id=2),
            ]
        )
        session.commit()
    engine.dispose()
    return path


def as_user(user_id: int, *permissions: str, roles: tuple[str, ...] = ()) -> AuthSession:
    """一条会话。菜单接口权限码和角色两道都卡，两个都要给才进得去。"""
    now = datetime.now(UTC)
    return AuthSession(
        user_id=user_id,
        tenant_id=DEFAULT_TENANT_ID,
        username="tester",
        nickname="Tester",
        issued_at=now,
        expires_at=now + timedelta(minutes=30),
        refresh_digest="digest",
        permissions=list(permissions),
        roles=list(roles),
    )


@pytest.fixture
def wired_client(client: TestClient, db_path: Path) -> Iterator[TestClient]:
    # NullPool：连接不进池，就不会有连接活到事件循环结束之后
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[session_scope] = override_session
    app.dependency_overrides[get_current_session] = lambda: as_user(
        SUPER_ADMIN_ID, ALL_PERMISSIONS, roles=(SUPER_ADMIN_ROLE_KEY,)
    )

    yield client

    app.dependency_overrides.clear()


def menus_in(db_path: Path) -> list[Menu]:
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        rows = list(session.scalars(select(Menu)).all())
    engine.dispose()
    return rows


def bindings_in(db_path: Path) -> list[int]:
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        rows = list(session.scalars(select(RoleMenu.menu_id)).all())
    engine.dispose()
    return rows


def test_the_real_chain_stores_a_menu_and_lists_it_back(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    created = wired_client.post(
        f"{v1_prefix}/system/menu",
        json={
            "parentId": 1,
            "menuName": "角色管理",
            "orderNum": 2,
            "menuType": "C",
            "path": "role",
            "component": "system/role/index",
            "perms": "system:role:list",
        },
    )

    assert created.status_code == 201, created.text
    assert [menu.menu_name for menu in menus_in(db_path)] == ["系统管理", "用户管理", "角色管理"]

    listed = wired_client.get(f"{v1_prefix}/system/menu/list", params={"parentId": 1})
    assert [row["menuName"] for row in listed.json()["data"]] == ["用户管理", "角色管理"]


def test_a_normal_user_gets_the_routes_his_role_grants(
    wired_client: TestClient, v1_prefix: str
) -> None:
    app.dependency_overrides[get_current_session] = lambda: as_user(NORMAL_USER_ID)

    response = wired_client.get(f"{v1_prefix}/system/menu/getRouters")

    assert response.status_code == 200
    assert response.json()["data"] == [
        {
            "name": "System1",
            "path": "/system",
            "hidden": False,
            "redirect": "noRedirect",
            "component": "Layout",
            "alwaysShow": True,
            # meta 的五个键一个不少，用不上的发 null：RuoYi 的 MetaVo 没有 @JsonInclude
            "meta": {
                "title": "系统管理",
                "icon": "#",
                "noCache": False,
                "link": None,
                "activeMenu": None,
            },
            "children": [
                {
                    "name": "User100",
                    "path": "user",
                    "hidden": False,
                    "component": "system/user/index",
                    "meta": {
                        "title": "用户管理",
                        "icon": "#",
                        "noCache": False,
                        "link": None,
                        "activeMenu": None,
                    },
                }
            ],
        }
    ]


def test_a_menu_a_role_uses_is_refused_and_stays(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.delete(f"{v1_prefix}/system/menu/100")

    assert response.status_code == 409
    assert response.json()["msg"] == "菜单已分配给角色，不允许删除"
    assert len(menus_in(db_path)) == 2


def test_a_cascade_delete_takes_the_role_bindings_with_it(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    """两次写要落在同一个事务里，菜单没了而绑定还在的话，同 id 的新菜单会凭空带上授权。"""
    response = wired_client.delete(f"{v1_prefix}/system/menu/cascade/1,100")

    assert response.status_code == 200
    assert menus_in(db_path) == []
    assert bindings_in(db_path) == []


def test_the_role_menu_tree_comes_from_the_real_binding_table(
    wired_client: TestClient, v1_prefix: str
) -> None:
    response = wired_client.get(f"{v1_prefix}/system/menu/roleMenuTreeselect/2")

    assert response.status_code == 200
    # 角色是关联显示的，父节点由前端自己算，接口只回末级
    assert response.json()["data"]["checkedKeys"] == [100]
    assert [node["id"] for node in response.json()["data"]["menus"]] == [1]


def test_a_normal_account_cannot_reach_the_management_endpoints(
    wired_client: TestClient, v1_prefix: str
) -> None:
    app.dependency_overrides[get_current_session] = lambda: as_user(NORMAL_USER_ID)

    response = wired_client.get(f"{v1_prefix}/system/menu/list")

    assert response.status_code == 403
