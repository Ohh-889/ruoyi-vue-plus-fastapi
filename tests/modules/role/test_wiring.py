"""装配的冒烟测试：真的走一遍 HTTP → role → dept/user → sqlite。

test_router.py 把 service 换成了替身，test_service.py 自己 new 出对象，两边都验不到
dependencies.py 那几根线：少接一个、或者跨模块那步接错了 service，它们照样全绿。

只有认证和 redis 被换掉（后者用 fakeredis，字典缓存要它），超管判定、部门树、角色有没有人
挂着、导出的状态文案都走真实实现。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path

import pytest
from fakeredis import FakeServer
from fastapi.testclient import TestClient
from python_calamine import load_workbook
from sqlalchemy import create_engine, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base, session_scope
from app.infra.redis import get_redis_client
from app.main import app
from app.modules.auth.dependencies import get_current_session
from app.modules.auth.session import AuthSession
from app.modules.dept.models import Dept
from app.modules.dict.models import DictData
from app.modules.menu.constants import ALL_PERMISSIONS
from app.modules.role.models import Role, RoleDept, RoleMenu
from app.modules.user.constants import SUPER_ADMIN_ID
from app.modules.user.models import User, UserRole
from app.shared.enums import Status
from tests.infra.redis.conftest import FakePrefixedRedis

NORMAL_USER_ID = 7
FREE_USER_ID = 8
HELD_ROLE_ID = 3
FREE_ROLE_ID = 4


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """文件库而不是 :memory:。

    请求跑在 TestClient 自己的事件循环里，内存库的连接一还回去数据就没了，也没法从外面读出来
    断言。建表和铺数据用同步引擎，免得在两个事件循环之间传连接。
    """
    path = tmp_path / "role-wiring.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(
            [
                User(id=SUPER_ADMIN_ID, tenant_id=DEFAULT_TENANT_ID, username="admin"),
                User(id=NORMAL_USER_ID, tenant_id=DEFAULT_TENANT_ID, username="alice"),
                User(id=FREE_USER_ID, tenant_id=DEFAULT_TENANT_ID, username="bob"),
                Dept(
                    id=100,
                    tenant_id=DEFAULT_TENANT_ID,
                    parent_id=0,
                    ancestors="0",
                    dept_name="研发部",
                ),
                Dept(
                    id=101,
                    tenant_id=DEFAULT_TENANT_ID,
                    parent_id=100,
                    ancestors="0,100",
                    dept_name="后端组",
                ),
                Role(
                    id=HELD_ROLE_ID,
                    tenant_id=DEFAULT_TENANT_ID,
                    role_name="运维",
                    role_key="ops",
                    role_sort=3,
                    status=Status.NORMAL,
                ),
                Role(
                    id=FREE_ROLE_ID,
                    tenant_id=DEFAULT_TENANT_ID,
                    role_name="访客",
                    role_key="guest",
                    role_sort=4,
                    status=Status.NORMAL,
                ),
                RoleDept(role_id=FREE_ROLE_ID, dept_id=101),
                DictData(
                    id=1,
                    tenant_id=DEFAULT_TENANT_ID,
                    dict_sort=1,
                    dict_label="正常",
                    dict_value="0",
                    dict_type="sys_normal_disable",
                ),
                UserRole(user_id=NORMAL_USER_ID, role_id=HELD_ROLE_ID),
            ]
        )
        session.commit()
    engine.dispose()
    return path


def as_user(user_id: int, *permissions: str) -> AuthSession:
    """一条会话。不给权限码就是个什么管理接口都进不去的普通账号。"""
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
    )


@pytest.fixture
def wired_client(client: TestClient, db_path: Path) -> Iterator[TestClient]:
    # NullPool：连接不进池，就不会有连接活到事件循环结束之后
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    redis = FakePrefixedRedis(server=FakeServer(), key_prefix="test", decode_responses=True)

    app.dependency_overrides[session_scope] = override_session
    app.dependency_overrides[get_current_session] = lambda: as_user(SUPER_ADMIN_ID, ALL_PERMISSIONS)
    app.dependency_overrides[get_redis_client] = lambda: redis

    yield client

    app.dependency_overrides.clear()


def rows_in[T](db_path: Path, model: type[T]) -> list[T]:
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        rows = list(session.scalars(select(model)).all())
    engine.dispose()
    return rows


def test_the_real_chain_stores_a_role_with_its_menu_grants(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    created = wired_client.post(
        f"{v1_prefix}/system/role",
        json={"roleName": "审计", "roleKey": "audit", "roleSort": 5, "menuIds": [100, 101]},
    )

    assert created.status_code == 201, created.text
    role_id = created.json()["data"]["roleId"]
    assert {row.menu_id for row in rows_in(db_path, RoleMenu) if row.role_id == role_id} == {
        100,
        101,
    }

    listed = wired_client.get(f"{v1_prefix}/system/role/list", params={"roleKey": "audit"})
    assert [row["roleName"] for row in listed.json()["data"]["records"]] == ["审计"]


def test_a_role_someone_holds_is_refused_and_stays(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.delete(f"{v1_prefix}/system/role/{HELD_ROLE_ID}")

    assert response.status_code == 409
    assert response.json()["msg"] == "角色已分配用户，不允许删除"
    assert [row.del_flag for row in rows_in(db_path, Role) if row.id == HELD_ROLE_ID] == ["0"]


def test_a_role_someone_holds_cannot_be_disabled(wired_client: TestClient, v1_prefix: str) -> None:
    response = wired_client.put(
        f"{v1_prefix}/system/role/changeStatus", json={"roleId": HELD_ROLE_ID, "status": "1"}
    )

    assert response.status_code == 409
    assert response.json()["msg"] == "角色已分配用户，不允许停用"


def test_the_super_admin_role_cannot_be_touched(wired_client: TestClient, v1_prefix: str) -> None:
    response = wired_client.put(
        f"{v1_prefix}/system/role/changeStatus", json={"roleId": 1, "status": "1"}
    )

    assert response.status_code == 409
    assert response.json()["msg"] == "不允许操作超级管理员角色"


def test_the_department_tree_comes_from_the_dept_module(
    wired_client: TestClient, v1_prefix: str
) -> None:
    response = wired_client.get(f"{v1_prefix}/system/role/deptTree/{FREE_ROLE_ID}")

    assert response.status_code == 200
    assert response.json()["data"] == {
        "checkedKeys": [101],
        "depts": [
            {
                "id": 100,
                "parentId": 0,
                "label": "研发部",
                "weight": 0,
                "disabled": False,
                "children": [
                    {"id": 101, "parentId": 100, "label": "后端组", "weight": 0, "disabled": False}
                ],
            }
        ],
    }


def test_the_allocated_and_unallocated_lists_split_the_real_users(
    wired_client: TestClient, v1_prefix: str
) -> None:
    allocated = wired_client.get(
        f"{v1_prefix}/system/role/authUser/allocatedList", params={"roleId": HELD_ROLE_ID}
    )
    unallocated = wired_client.get(
        f"{v1_prefix}/system/role/authUser/unallocatedList", params={"roleId": HELD_ROLE_ID}
    )

    assert [row["userName"] for row in allocated.json()["data"]["records"]] == ["alice"]
    assert [row["userName"] for row in unallocated.json()["data"]["records"]] == ["admin", "bob"]


def test_authorising_a_user_shows_up_in_the_allocated_list(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    granted = wired_client.put(
        f"{v1_prefix}/system/role/authUser/selectAll",
        params={"roleId": FREE_ROLE_ID, "userIds": str(FREE_USER_ID)},
    )

    assert granted.status_code == 200, granted.text
    assert (FREE_USER_ID, FREE_ROLE_ID) in {
        (row.user_id, row.role_id) for row in rows_in(db_path, UserRole)
    }

    listed = wired_client.get(
        f"{v1_prefix}/system/role/authUser/allocatedList", params={"roleId": FREE_ROLE_ID}
    )
    assert [row["userName"] for row in listed.json()["data"]["records"]] == ["bob"]


def test_nobody_may_change_their_own_roles(wired_client: TestClient, v1_prefix: str) -> None:
    response = wired_client.put(
        f"{v1_prefix}/system/role/authUser/selectAll",
        params={"roleId": FREE_ROLE_ID, "userIds": str(SUPER_ADMIN_ID)},
    )

    assert response.status_code == 409
    assert response.json()["msg"] == "不允许修改当前用户的角色"


def test_the_data_scope_endpoint_rewrites_the_department_grants(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.put(
        f"{v1_prefix}/system/role/dataScope",
        json={"roleId": FREE_ROLE_ID, "dataScope": "2", "deptIds": [100]},
    )

    assert response.status_code == 200, response.text
    assert [row.dept_id for row in rows_in(db_path, RoleDept) if row.role_id == FREE_ROLE_ID] == [
        100
    ]


def test_a_normal_account_cannot_reach_the_management_endpoints(
    wired_client: TestClient, v1_prefix: str
) -> None:
    app.dependency_overrides[get_current_session] = lambda: as_user(NORMAL_USER_ID)

    response = wired_client.get(f"{v1_prefix}/system/role/list")

    assert response.status_code == 403


def test_the_export_walks_the_real_chain_and_translates_the_status(
    wired_client: TestClient, v1_prefix: str
) -> None:
    """字典文案是从 dict 模块真查出来的，替身把那根线遮住了。"""
    response = wired_client.post(f"{v1_prefix}/system/role/export", params={"roleKey": "ops"})

    assert response.status_code == 200, response.text
    rows = list(load_workbook(BytesIO(response.content)).get_sheet_by_index(0).iter_rows())
    assert rows[0][:3] == ["角色序号", "角色名称", "角色权限"]
    assert [row[1] for row in rows[1:]] == ["运维"]
    # dataScope 走模块自己那张常量表，status 走字典表
    assert rows[1][4] == "全部数据权限"
    assert rows[1][7] == "正常"
