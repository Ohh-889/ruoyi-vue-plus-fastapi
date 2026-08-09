"""装配的冒烟测试：真的走一遍 HTTP → post → dept/user → sqlite。

test_router.py 把 service 换成了替身，test_service.py 自己 new 出对象，两边都验不到
api/deps.py 那几根线：少接一个、或者跨模块那步接错了 service，它们照样全绿。

只有认证被换掉（不起 redis），部门名查询、岗位有没有人挂着都走真实实现。授权同样是摆好的
——它在签发令牌时就算完存进会话了，算的那条链由 tests/modules/permission/ 覆盖。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from python_calamine import load_workbook
from sqlalchemy import create_engine, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base, session_scope
from app.main import app
from app.modules.auth.dependencies import get_current_session
from app.modules.auth.session import AuthSession
from app.modules.dept.models import Dept
from app.modules.dict.models import DictData
from app.modules.menu.constants import ALL_PERMISSIONS
from app.modules.post.models import Post
from app.modules.user.constants import SUPER_ADMIN_ID
from app.modules.user.models import User, UserPost
from app.shared.enums import Status

NORMAL_USER_ID = 7
HELD_POST_ID = 2


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """文件库而不是 :memory:。

    请求跑在 TestClient 自己的事件循环里，内存库的连接一还回去数据就没了，也没法从外面读出来
    断言。建表和铺数据用同步引擎，免得在两个事件循环之间传连接。
    """
    path = tmp_path / "post-wiring.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(
            [
                User(id=SUPER_ADMIN_ID, tenant_id=DEFAULT_TENANT_ID, username="admin"),
                User(id=NORMAL_USER_ID, tenant_id=DEFAULT_TENANT_ID, username="alice"),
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
                Post(
                    id=HELD_POST_ID,
                    tenant_id=DEFAULT_TENANT_ID,
                    dept_id=101,
                    post_code="se",
                    post_name="后端工程师",
                    post_sort=2,
                    status=Status.NORMAL,
                ),
                DictData(
                    id=1,
                    tenant_id=DEFAULT_TENANT_ID,
                    dict_sort=1,
                    dict_label="正常",
                    dict_value="0",
                    dict_type="sys_normal_disable",
                ),
                UserPost(user_id=NORMAL_USER_ID, post_id=HELD_POST_ID),
            ]
        )
        session.commit()
    engine.dispose()
    return path


def as_user(user_id: int, *permissions: str) -> AuthSession:
    """摆一条会话。授权是登录时算好存进去的，这里直接给出结果。

    真的算一遍要连菜单和角色表，那条链由 tests/modules/permission/test_service.py 覆盖。
    """
    now = datetime.now(UTC)
    return AuthSession(
        permissions=list(permissions),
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
    app.dependency_overrides[get_current_session] = lambda: as_user(SUPER_ADMIN_ID, ALL_PERMISSIONS)

    yield client

    app.dependency_overrides.clear()


def posts_in(db_path: Path) -> list[Post]:
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        rows = list(session.scalars(select(Post)).all())
    engine.dispose()
    return rows


def test_the_real_chain_stores_a_post_and_lists_it_back(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    created = wired_client.post(
        f"{v1_prefix}/system/post",
        json={"deptId": 100, "postCode": "ceo", "postName": "董事长", "postSort": 1},
    )

    assert created.status_code == 201, created.text
    # 部门名是真的查了一次部门表
    assert created.json()["data"]["deptName"] == "研发部"
    assert {post.post_code for post in posts_in(db_path)} == {"ceo", "se"}

    listed = wired_client.get(f"{v1_prefix}/system/post/list", params={"deptId": 100})
    assert [row["postName"] for row in listed.json()["data"]["records"]] == ["董事长"]


def test_the_belonging_department_filter_walks_the_real_tree(
    wired_client: TestClient, v1_prefix: str
) -> None:
    response = wired_client.get(f"{v1_prefix}/system/post/list", params={"belongDeptId": 100})

    assert response.status_code == 200
    # 岗位挂在子部门 101 上，按归属部门 100 查要连子部门一起
    assert [row["deptName"] for row in response.json()["data"]["records"]] == ["后端组"]


def test_a_post_someone_holds_is_refused_and_stays(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.delete(f"{v1_prefix}/system/post/{HELD_POST_ID}")

    assert response.status_code == 409
    assert response.json()["msg"] == "岗位已分配用户，不允许删除"
    assert len(posts_in(db_path)) == 1


def test_a_post_someone_holds_cannot_be_disabled(wired_client: TestClient, v1_prefix: str) -> None:
    response = wired_client.put(
        f"{v1_prefix}/system/post",
        json={
            "postId": HELD_POST_ID,
            "deptId": 101,
            "postCode": "se",
            "postName": "后端工程师",
            "postSort": 2,
            "status": "1",
        },
    )

    assert response.status_code == 409
    assert response.json()["msg"] == "岗位下存在已分配用户，不允许停用"


def test_the_dropdown_comes_from_the_real_table(wired_client: TestClient, v1_prefix: str) -> None:
    response = wired_client.get(
        f"{v1_prefix}/system/post/optionselect", params={"postIds": str(HELD_POST_ID)}
    )

    assert response.status_code == 200
    assert [row["postCode"] for row in response.json()["data"]] == ["se"]


def test_the_department_tree_comes_from_the_dept_module(
    wired_client: TestClient, v1_prefix: str
) -> None:
    response = wired_client.get(f"{v1_prefix}/system/post/deptTree")

    assert response.status_code == 200
    assert response.json()["data"] == [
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
    ]


def test_an_account_without_the_permission_code_is_refused(
    wired_client: TestClient, v1_prefix: str
) -> None:
    app.dependency_overrides[get_current_session] = lambda: as_user(NORMAL_USER_ID)

    response = wired_client.get(f"{v1_prefix}/system/post/list")

    assert response.status_code == 403


def test_the_export_walks_the_real_chain_and_translates_the_status(
    wired_client: TestClient, v1_prefix: str
) -> None:
    """状态文案是从 dict 模块真查出来的，替身把那根线遮住了。"""
    response = wired_client.post(f"{v1_prefix}/system/post/export", params={"postCode": "se"})

    assert response.status_code == 200, response.text
    rows = list(load_workbook(BytesIO(response.content)).get_sheet_by_index(0).iter_rows())
    assert rows[0][:4] == ["岗位序号", "部门id", "岗位编码", "岗位名称"]
    assert [row[3] for row in rows[1:]] == ["后端工程师"]
    assert rows[1][6] == "正常"
