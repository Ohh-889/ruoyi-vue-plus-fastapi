"""装配的冒烟测试：真的走一遍 HTTP → client → sqlite。

test_router.py 把 service 换成了替身，test_admin_service.py 自己 new 出对象，两边都验不到
dependencies.py 那几根线：少接一个、或者导出文案那步接错了 dict 模块的 service，它们照样全绿。

只有认证和 redis 被换掉（后者用 fakeredis，字典缓存要它），超管判定和导出的状态文案都走真实
实现。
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
from app.modules.client.models import Client
from app.modules.dict.models import DictData
from app.modules.menu.constants import ALL_PERMISSIONS
from app.modules.user.constants import SUPER_ADMIN_ID
from app.modules.user.models import User
from app.shared.enums import Status
from tests.infra.redis.conftest import FakePrefixedRedis

NORMAL_USER_ID = 7
PC_CLIENT_ID = "e5cd7e4891bf95d1d19206ce24a7b32e"


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """文件库而不是 :memory:。

    请求跑在 TestClient 自己的事件循环里，内存库的连接一还回去数据就没了，也没法从外面读出来
    断言。建表和铺数据用同步引擎，免得在两个事件循环之间传连接。
    """
    path = tmp_path / "client-wiring.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(
            [
                User(id=SUPER_ADMIN_ID, tenant_id=DEFAULT_TENANT_ID, username="admin"),
                User(id=NORMAL_USER_ID, tenant_id=DEFAULT_TENANT_ID, username="alice"),
                Client(
                    id=1,
                    client_id=PC_CLIENT_ID,
                    client_key="pc",
                    client_secret="pc123",
                    grant_type="password,social",
                    device_type="pc",
                    active_timeout=1800,
                    timeout=604800,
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


def rows_in(db_path: Path) -> list[Client]:
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        rows = list(session.scalars(select(Client).order_by(Client.id)).all())
    engine.dispose()
    return rows


def test_the_real_chain_stores_a_client_with_a_generated_id(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    created = wired_client.post(
        f"{v1_prefix}/system/client",
        json={
            "clientKey": "app",
            "clientSecret": "app123",
            "grantTypeList": ["password", "sms"],
            "deviceType": "android",
        },
    )

    assert created.status_code == 201, created.text
    client_id = created.json()["data"]["clientId"]
    assert [row.client_id for row in rows_in(db_path) if row.client_key == "app"] == [client_id]

    listed = wired_client.get(f"{v1_prefix}/system/client/list", params={"clientKey": "app"})
    assert [row["grantTypeList"] for row in listed.json()["data"]["records"]] == [
        ["password", "sms"]
    ]


def test_a_taken_client_key_is_refused_and_nothing_is_written(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.post(
        f"{v1_prefix}/system/client",
        json={"clientKey": "pc", "clientSecret": "another", "grantTypeList": ["password"]},
    )

    assert response.status_code == 409
    assert response.json()["msg"] == "客户端key已存在"
    assert [row.client_secret for row in rows_in(db_path)] == ["pc123"]


def test_changing_the_status_reaches_the_row(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.put(
        f"{v1_prefix}/system/client/changeStatus",
        json={"clientId": PC_CLIENT_ID, "status": "1"},
    )

    assert response.status_code == 200, response.text
    assert [row.status for row in rows_in(db_path)] == ["1"]


def test_deleting_is_a_soft_delete(wired_client: TestClient, v1_prefix: str, db_path: Path) -> None:
    response = wired_client.delete(f"{v1_prefix}/system/client/1")

    assert response.status_code == 200, response.text
    assert [row.del_flag for row in rows_in(db_path)] == ["1"]
    listed = wired_client.get(f"{v1_prefix}/system/client/list")
    assert listed.json()["data"]["records"] == []


def test_a_normal_account_cannot_reach_the_management_endpoints(
    wired_client: TestClient, v1_prefix: str
) -> None:
    app.dependency_overrides[get_current_session] = lambda: as_user(NORMAL_USER_ID)

    response = wired_client.get(f"{v1_prefix}/system/client/list")

    assert response.status_code == 403


def test_the_export_walks_the_real_chain_and_translates_the_status(
    wired_client: TestClient, v1_prefix: str
) -> None:
    """字典文案是从 dict 模块真查出来的，替身把那根线遮住了。"""
    response = wired_client.post(f"{v1_prefix}/system/client/export", params={"clientKey": "pc"})

    assert response.status_code == 200, response.text
    rows = list(load_workbook(BytesIO(response.content)).get_sheet_by_index(0).iter_rows())
    assert rows[0][:3] == ["id", "客户端id", "客户端key"]
    assert [row[2] for row in rows[1:]] == ["pc"]
    assert rows[1][7] == "正常"
