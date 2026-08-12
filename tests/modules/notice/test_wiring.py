"""装配的冒烟测试：真的走一遍 HTTP → notice → user → sqlite。

test_router.py 把 service 换成了替身，test_service.py 自己 new 出对象，两边都验不到
api/deps.py 那几根线：少接一个、或者跨模块那步接错了 service，它们照样全绿。

只有认证被换掉（不起 redis），超管判定和创建人账号名都走真实实现。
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
from app.modules.menu.constants import ALL_PERMISSIONS
from app.modules.notice.models import Notice
from app.modules.user.constants import SUPER_ADMIN_ID
from app.modules.user.models import User

NORMAL_USER_ID = 7
EXISTING_NOTICE_ID = 2


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """文件库而不是 :memory:。

    请求跑在 TestClient 自己的事件循环里，内存库的连接一还回去数据就没了，也没法从外面读出来
    断言。建表和铺数据用同步引擎，免得在两个事件循环之间传连接。
    """
    path = tmp_path / "notice-wiring.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(
            [
                User(id=SUPER_ADMIN_ID, tenant_id=DEFAULT_TENANT_ID, username="admin"),
                User(id=NORMAL_USER_ID, tenant_id=DEFAULT_TENANT_ID, username="alice"),
                Notice(
                    id=EXISTING_NOTICE_ID,
                    tenant_id=DEFAULT_TENANT_ID,
                    notice_title="维护通知",
                    notice_type="1",
                    notice_content="维护内容",
                    status="0",
                    create_by=NORMAL_USER_ID,
                ),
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

    app.dependency_overrides[session_scope] = override_session
    app.dependency_overrides[get_current_session] = lambda: as_user(SUPER_ADMIN_ID, ALL_PERMISSIONS)

    yield client

    app.dependency_overrides.clear()


def notices_in(db_path: Path) -> list[Notice]:
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        rows = list(session.scalars(select(Notice)).all())
    engine.dispose()
    return rows


def test_the_real_chain_stores_a_notice_and_lists_it_back(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    created = wired_client.post(
        f"{v1_prefix}/system/notice",
        json={"noticeTitle": "新版本发布", "noticeType": "2", "noticeContent": "新版本内容"},
    )

    assert created.status_code == 201, created.text
    assert {notice.notice_title for notice in notices_in(db_path)} == {"维护通知", "新版本发布"}

    listed = wired_client.get(f"{v1_prefix}/system/notice/list", params={"noticeType": "2"})
    assert [row["noticeTitle"] for row in listed.json()["data"]["records"]] == ["新版本发布"]


def test_the_creator_name_is_really_read_from_the_user_table(
    wired_client: TestClient, v1_prefix: str
) -> None:
    response = wired_client.get(f"{v1_prefix}/system/notice/{EXISTING_NOTICE_ID}")

    assert response.status_code == 200
    assert response.json()["data"]["createByName"] == "alice"


def test_the_creator_filter_walks_the_real_user_table(
    wired_client: TestClient, v1_prefix: str
) -> None:
    mine = wired_client.get(f"{v1_prefix}/system/notice/list", params={"createByName": "alice"})
    others = wired_client.get(f"{v1_prefix}/system/notice/list", params={"createByName": "admin"})

    assert [row["noticeId"] for row in mine.json()["data"]["records"]] == [EXISTING_NOTICE_ID]
    assert others.json()["data"]["records"] == []


def test_a_missing_id_leaves_the_whole_batch_alone(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.delete(f"{v1_prefix}/system/notice/{EXISTING_NOTICE_ID},404")

    assert response.status_code == 404
    assert response.json()["msg"] == "公告不存在"
    assert len(notices_in(db_path)) == 1


def test_a_normal_account_cannot_reach_the_management_endpoints(
    wired_client: TestClient, v1_prefix: str
) -> None:
    app.dependency_overrides[get_current_session] = lambda: as_user(NORMAL_USER_ID)

    response = wired_client.get(f"{v1_prefix}/system/notice/list")

    assert response.status_code == 403
