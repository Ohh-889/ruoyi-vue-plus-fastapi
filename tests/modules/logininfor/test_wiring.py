"""装配的冒烟测试：真的走一遍 HTTP → logininfor → sqlite。

test_router.py 把 service 换成了替身，test_service.py 自己 new 出对象，两边都验不到
dependencies.py 那几根线：少接一个它们照样全绿。

只有认证被换掉（不起 redis），超管判定走真实实现。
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
from app.modules.dict.models import DictData
from app.modules.logininfor.constants import LoginStatus
from app.modules.logininfor.models import LoginInfo
from app.modules.menu.constants import ALL_PERMISSIONS
from app.modules.user.constants import SUPER_ADMIN_ID
from app.modules.user.models import User
from tests.infra.redis.conftest import FakePrefixedRedis

NORMAL_USER_ID = 7


def a_row(info_id: int, *, user_name: str, status: LoginStatus) -> LoginInfo:
    return LoginInfo(
        id=info_id,
        tenant_id=DEFAULT_TENANT_ID,
        user_name=user_name,
        client_key="pc",
        device_type="pc",
        status=status,
        ipaddr="10.0.0.9",
        login_location="内网IP",
        browser="Chrome",
        os="macOS",
        msg="登录成功",
        login_time=datetime(2026, 8, 5, 10, 30, 0),
    )


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """文件库而不是 :memory:。

    请求跑在 TestClient 自己的事件循环里，内存库的连接一还回去数据就没了，也没法从外面读出来
    断言。建表和铺数据用同步引擎，免得在两个事件循环之间传连接。
    """
    path = tmp_path / "logininfor-wiring.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(
            [
                User(id=SUPER_ADMIN_ID, tenant_id=DEFAULT_TENANT_ID, username="admin"),
                User(id=NORMAL_USER_ID, tenant_id=DEFAULT_TENANT_ID, username="alice"),
                a_row(1, user_name="admin", status=LoginStatus.SUCCESS),
                a_row(2, user_name="alice", status=LoginStatus.FAIL),
                DictData(
                    id=1,
                    tenant_id=DEFAULT_TENANT_ID,
                    dict_sort=1,
                    dict_label="失败",
                    dict_value="1",
                    dict_type="sys_common_status",
                ),
                DictData(
                    id=2,
                    tenant_id=DEFAULT_TENANT_ID,
                    dict_sort=1,
                    dict_label="PC",
                    dict_value="pc",
                    dict_type="sys_device_type",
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


def records_in(db_path: Path) -> list[int]:
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        ids = list(session.scalars(select(LoginInfo.id)).all())
    engine.dispose()
    return ids


def test_the_real_chain_lists_the_newest_record_first(
    wired_client: TestClient, v1_prefix: str
) -> None:
    response = wired_client.get(f"{v1_prefix}/monitor/logininfor/list")

    assert response.status_code == 200, response.text
    assert [row["infoId"] for row in response.json()["data"]["records"]] == [2, 1]


def test_the_filter_really_reaches_the_table(wired_client: TestClient, v1_prefix: str) -> None:
    response = wired_client.get(f"{v1_prefix}/monitor/logininfor/list", params={"status": "1"})

    assert [row["userName"] for row in response.json()["data"]["records"]] == ["alice"]


def test_a_batch_delete_really_removes_the_rows(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.delete(f"{v1_prefix}/monitor/logininfor/1")

    assert response.status_code == 200
    assert records_in(db_path) == [2]


def test_a_missing_id_leaves_the_whole_batch_alone(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.delete(f"{v1_prefix}/monitor/logininfor/1,404")

    assert response.status_code == 404
    assert response.json()["msg"] == "登录日志不存在"
    assert records_in(db_path) == [1, 2]


def test_cleaning_really_empties_the_table(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.delete(f"{v1_prefix}/monitor/logininfor/clean")

    assert response.status_code == 200
    assert records_in(db_path) == []


def test_the_export_walks_the_real_chain_and_translates_the_codes(
    wired_client: TestClient, v1_prefix: str
) -> None:
    """字典文案是从 dict 模块真查出来的，替身把那根线遮住了。"""
    response = wired_client.post(f"{v1_prefix}/monitor/logininfor/export", params={"status": "1"})

    assert response.status_code == 200, response.text
    rows = list(load_workbook(BytesIO(response.content)).get_sheet_by_index(0).iter_rows())
    assert rows[0][:3] == ["序号", "用户账号", "客户端"]
    assert [row[1] for row in rows[1:]] == ["alice"]
    assert rows[1][3:5] == ["PC", "失败"]


def test_a_normal_account_cannot_reach_the_management_endpoints(
    wired_client: TestClient, v1_prefix: str
) -> None:
    app.dependency_overrides[get_current_session] = lambda: as_user(NORMAL_USER_ID)

    response = wired_client.get(f"{v1_prefix}/monitor/logininfor/list")

    assert response.status_code == 403
