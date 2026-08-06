"""装配的冒烟测试：真的走一遍 HTTP → user → role/post/dept/tenant/menu → sqlite。

test_router.py 把 service 换成了替身，test_admin_service.py 自己 new 出对象，两边都验不到
`api/deps.py` 那几根线：少接一个、或者跨模块那步接错了 service，它们照样全绿。而这个模块的
装配恰恰是最容易接错的一处——查询走模块根上的 `dependencies.py`，写用例走 `api/deps.py`，
两者接反了就是一个 import 环。

只有认证被换掉（不起 redis），超管判定、角色候选、岗位候选、租户名额都走真实实现。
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
from app.modules.auth.api.deps import get_current_session
from app.modules.auth.session import AuthSession
from app.modules.dept.models import Dept
from app.modules.menu.models import Menu
from app.modules.post.models import Post
from app.modules.role.constants import SUPER_ADMIN_ROLE_ID
from app.modules.role.models import Role, RoleMenu
from app.modules.tenant.models import Tenant
from app.modules.user.constants import SUPER_ADMIN_ID
from app.modules.user.models import User, UserPost, UserRole
from app.shared.enums import Status

NORMAL_USER_ID = 7
DEPT_ID = 100
POST_ID = 4
OPS_ROLE_ID = 3
MENU_ID = 100


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """文件库而不是 :memory:。

    请求跑在 TestClient 自己的事件循环里，内存库的连接一还回去数据就没了，也没法从外面读出来
    断言。建表和铺数据用同步引擎，免得在两个事件循环之间传连接。
    """
    path = tmp_path / "user-wiring.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(
            [
                Tenant(tenant_id=DEFAULT_TENANT_ID, company_name="示例企业", account_count=-1),
                User(id=SUPER_ADMIN_ID, tenant_id=DEFAULT_TENANT_ID, username="admin"),
                User(
                    id=NORMAL_USER_ID,
                    tenant_id=DEFAULT_TENANT_ID,
                    username="alice",
                    dept_id=DEPT_ID,
                ),
                Dept(
                    id=DEPT_ID,
                    tenant_id=DEFAULT_TENANT_ID,
                    parent_id=0,
                    ancestors="0",
                    dept_name="研发部",
                ),
                Post(
                    id=POST_ID,
                    tenant_id=DEFAULT_TENANT_ID,
                    dept_id=DEPT_ID,
                    post_code="dev",
                    post_name="工程师",
                    post_sort=1,
                ),
                Role(
                    id=SUPER_ADMIN_ROLE_ID,
                    tenant_id=DEFAULT_TENANT_ID,
                    role_name="超级管理员",
                    role_key="superadmin",
                    role_sort=1,
                    status=Status.NORMAL,
                ),
                Role(
                    id=OPS_ROLE_ID,
                    tenant_id=DEFAULT_TENANT_ID,
                    role_name="运维",
                    role_key="ops",
                    role_sort=3,
                    status=Status.NORMAL,
                ),
                Menu(id=MENU_ID, parent_id=0, menu_name="用户管理", perms="system:user:list"),
                RoleMenu(role_id=OPS_ROLE_ID, menu_id=MENU_ID),
                UserRole(user_id=NORMAL_USER_ID, role_id=OPS_ROLE_ID),
            ]
        )
        session.commit()
    engine.dispose()
    return path


def as_user(user_id: int) -> AuthSession:
    now = datetime.now(UTC)
    return AuthSession(
        user_id=user_id,
        tenant_id=DEFAULT_TENANT_ID,
        username="tester",
        nickname="Tester",
        issued_at=now,
        expires_at=now + timedelta(minutes=30),
        refresh_digest="digest",
    )


@pytest.fixture
def wired_client(client: TestClient, db_path: Path) -> Iterator[TestClient]:
    # NullPool：连接不进池，就不会有连接活到事件循环结束之后
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[session_scope] = override_session
    app.dependency_overrides[get_current_session] = lambda: as_user(SUPER_ADMIN_ID)

    yield client

    app.dependency_overrides.clear()


def rows_in[T](db_path: Path, model: type[T]) -> list[T]:
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        rows = list(session.scalars(select(model)).all())
    engine.dispose()
    return rows


def test_the_real_chain_stores_a_user_with_its_role_and_post_grants(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    created = wired_client.post(
        f"{v1_prefix}/system/user",
        json={
            "userName": "bob",
            "nickName": "鲍勃",
            "password": "s3cret",
            "deptId": DEPT_ID,
            "roleIds": [OPS_ROLE_ID],
            "postIds": [POST_ID],
        },
    )

    assert created.status_code == 201, created.text
    user_id = created.json()["data"]["userId"]
    assert created.json()["data"]["deptName"] == "研发部"
    assert [row.role_id for row in rows_in(db_path, UserRole) if row.user_id == user_id] == [
        OPS_ROLE_ID
    ]
    assert [row.post_id for row in rows_in(db_path, UserPost) if row.user_id == user_id] == [
        POST_ID
    ]

    listed = wired_client.get(f"{v1_prefix}/system/user/list", params={"userName": "bob"})
    assert [row["userName"] for row in listed.json()["data"]["records"]] == ["bob"]


def test_the_stored_password_is_never_the_plaintext(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    wired_client.post(
        f"{v1_prefix}/system/user",
        json={"userName": "bob", "nickName": "鲍勃", "password": "s3cret"},
    )

    stored = [row.password for row in rows_in(db_path, User) if row.username == "bob"]
    assert stored != ["s3cret"]
    assert stored[0].startswith("$2")


def test_an_unknown_role_is_refused_by_the_role_module(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    """这一条验的就是 api/deps.py 把 RoleService 接上了：接错了就永远放行。"""
    response = wired_client.post(
        f"{v1_prefix}/system/user",
        json={"userName": "bob", "nickName": "鲍勃", "roleIds": [999]},
    )

    assert response.status_code == 404
    assert [row.username for row in rows_in(db_path, User)] == ["admin", "alice"]


def test_an_unknown_post_is_refused_by_the_post_module(
    wired_client: TestClient, v1_prefix: str
) -> None:
    response = wired_client.post(
        f"{v1_prefix}/system/user",
        json={"userName": "bob", "nickName": "鲍勃", "postIds": [999]},
    )

    assert response.status_code == 400
    assert response.json()["msg"] == "选中的岗位不存在，请刷新后重试"


def test_a_full_tenant_refuses_a_new_user(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    """名额判定接的是 tenant 模块，人数由 user 模块自己数。"""
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        tenant = session.scalars(select(Tenant)).one()
        tenant.account_count = 2
        session.commit()
    engine.dispose()

    response = wired_client.post(
        f"{v1_prefix}/system/user", json={"userName": "bob", "nickName": "鲍勃"}
    )

    assert response.status_code == 409
    assert response.json()["msg"] == "租户的用户数已达上限"


def test_the_super_admin_role_cannot_be_handed_to_an_ordinary_user(
    wired_client: TestClient, v1_prefix: str
) -> None:
    response = wired_client.post(
        f"{v1_prefix}/system/user",
        json={"userName": "bob", "nickName": "鲍勃", "roleIds": [SUPER_ADMIN_ROLE_ID]},
    )

    assert response.status_code == 403
    assert response.json()["msg"] == "不允许为普通用户分配超级管理员角色"


def test_the_detail_pulls_both_option_lists_from_their_own_modules(
    wired_client: TestClient, v1_prefix: str
) -> None:
    response = wired_client.get(f"{v1_prefix}/system/user/{NORMAL_USER_ID}")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["user"]["deptName"] == "研发部"
    assert data["roleIds"] == [OPS_ROLE_ID]
    # 超管角色不在普通账号的候选里
    assert [row["roleId"] for row in data["roles"]] == [OPS_ROLE_ID]
    # 岗位候选按他所在的部门取
    assert [row["postName"] for row in data["posts"]] == ["工程师"]


def test_get_info_assembles_permissions_from_the_menu_module(
    wired_client: TestClient, v1_prefix: str
) -> None:
    app.dependency_overrides[get_current_session] = lambda: as_user(NORMAL_USER_ID)

    response = wired_client.get(f"{v1_prefix}/system/user/getInfo")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["user"]["userName"] == "alice"
    assert data["permissions"] == ["system:user:list"]
    assert data["roles"] == ["ops"]


def test_get_info_gives_the_super_admin_the_wildcard(
    wired_client: TestClient, v1_prefix: str
) -> None:
    response = wired_client.get(f"{v1_prefix}/system/user/getInfo")

    assert response.json()["data"]["permissions"] == ["*:*:*"]


def test_granting_roles_rewrites_the_bindings(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.put(
        f"{v1_prefix}/system/user/authRole", params={"userId": NORMAL_USER_ID, "roleIds": ""}
    )

    assert response.status_code == 200, response.text
    assert [row for row in rows_in(db_path, UserRole) if row.user_id == NORMAL_USER_ID] == []


def test_deleting_a_user_archives_the_name_and_clears_the_bindings(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.delete(f"{v1_prefix}/system/user/{NORMAL_USER_ID}")

    assert response.status_code == 200, response.text
    archived = [row for row in rows_in(db_path, User) if row.id == NORMAL_USER_ID][0]
    assert archived.username == f"alice#{NORMAL_USER_ID}"
    assert archived.del_flag == "1"
    assert [row for row in rows_in(db_path, UserRole) if row.user_id == NORMAL_USER_ID] == []


def test_the_super_admin_account_survives_a_delete_attempt(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.delete(f"{v1_prefix}/system/user/{SUPER_ADMIN_ID}")

    assert response.status_code == 403
    assert [row.username for row in rows_in(db_path, User) if row.id == SUPER_ADMIN_ID] == ["admin"]


def test_the_dept_tree_comes_from_the_dept_module(wired_client: TestClient, v1_prefix: str) -> None:
    response = wired_client.get(f"{v1_prefix}/system/user/deptTree")

    assert response.status_code == 200
    assert response.json()["data"] == [
        {"id": DEPT_ID, "parentId": 0, "label": "研发部", "weight": 0, "disabled": False}
    ]


def test_a_normal_account_cannot_reach_the_management_endpoints(
    wired_client: TestClient, v1_prefix: str
) -> None:
    app.dependency_overrides[get_current_session] = lambda: as_user(NORMAL_USER_ID)

    response = wired_client.get(f"{v1_prefix}/system/user/list")

    assert response.status_code == 403
