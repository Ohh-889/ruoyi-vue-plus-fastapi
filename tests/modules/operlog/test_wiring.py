"""装配的冒烟测试：真的走一遍 HTTP → operlog → sqlite。

test_router.py 把 service 换成了替身，test_service.py 自己 new 出对象，两边都验不到
api/deps.py 那几根线：少接一个它们照样全绿。

只有认证被换掉，缓存用 fakeredis，其余都是真实实现：超管判定、导出的字典文案都真跑一遍。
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
from app.modules.menu.constants import ALL_PERMISSIONS
from app.modules.operlog.models import OperLog
from app.modules.user.constants import SUPER_ADMIN_ID
from app.modules.user.models import User
from tests.infra.redis.conftest import FakePrefixedRedis

NORMAL_USER_ID = 7


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """文件库而不是 :memory:。

    请求跑在 TestClient 自己的事件循环里，内存库的连接一还回去数据就没了，也没法从外面读出来
    断言。建表和铺数据用同步引擎，免得在两个事件循环之间传连接。
    """
    path = tmp_path / "operlog-wiring.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(
            [
                User(id=SUPER_ADMIN_ID, tenant_id=DEFAULT_TENANT_ID, username="admin"),
                User(id=NORMAL_USER_ID, tenant_id=DEFAULT_TENANT_ID, username="alice"),
                a_row(1, title="用户管理", business_type=1),
                a_row(2, title="角色管理", business_type=3),
                DictData(
                    id=1,
                    tenant_id=DEFAULT_TENANT_ID,
                    dict_sort=1,
                    dict_label="删除",
                    dict_value="3",
                    dict_type="sys_oper_type",
                ),
                DictData(
                    id=2,
                    tenant_id=DEFAULT_TENANT_ID,
                    dict_sort=1,
                    dict_label="成功",
                    dict_value="0",
                    dict_type="sys_common_status",
                ),
            ]
        )
        session.commit()
    engine.dispose()
    return path


def a_row(oper_id: int, *, title: str, business_type: int) -> OperLog:
    return OperLog(
        id=oper_id,
        tenant_id=DEFAULT_TENANT_ID,
        title=title,
        business_type=business_type,
        oper_name="admin",
        oper_ip="10.0.0.9",
        status=0,
        oper_time=datetime(2026, 8, 5, 10, 30, 0),
        cost_time=12,
    )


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
    # 导出的字典文案要过 dict 模块的缓存，那一层认真进出 redis
    app.dependency_overrides[get_redis_client] = lambda: redis

    yield client

    app.dependency_overrides.clear()


def logs_in(db_path: Path) -> list[int]:
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        ids = list(session.scalars(select(OperLog.id)).all())
    engine.dispose()
    return ids


def test_the_real_chain_lists_the_newest_log_first(
    wired_client: TestClient, v1_prefix: str
) -> None:
    response = wired_client.get(f"{v1_prefix}/monitor/operlog/list")

    assert response.status_code == 200, response.text
    assert [row["operId"] for row in response.json()["data"]["records"]] == [2, 1]


def test_the_filter_really_reaches_the_table(wired_client: TestClient, v1_prefix: str) -> None:
    response = wired_client.get(f"{v1_prefix}/monitor/operlog/list", params={"businessTypes": "3"})

    assert [row["title"] for row in response.json()["data"]["records"]] == ["角色管理"]


def test_a_batch_delete_really_removes_the_rows(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.delete(f"{v1_prefix}/monitor/operlog/1")

    assert response.status_code == 200
    assert logs_in(db_path) == [2]


def test_a_missing_id_leaves_the_whole_batch_alone(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.delete(f"{v1_prefix}/monitor/operlog/1,404")

    assert response.status_code == 404
    assert response.json()["msg"] == "操作日志不存在"
    assert logs_in(db_path) == [1, 2]


def test_cleaning_really_empties_the_table(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.delete(f"{v1_prefix}/monitor/operlog/clean")

    assert response.status_code == 200
    assert logs_in(db_path) == []


def test_the_export_walks_the_real_chain_and_translates_the_codes(
    wired_client: TestClient, v1_prefix: str
) -> None:
    """字典文案是从 dict 模块真查出来的，替身把那根线遮住了。"""
    response = wired_client.post(f"{v1_prefix}/monitor/operlog/export", params={"businessType": 3})

    assert response.status_code == 200, response.text
    rows = list(load_workbook(BytesIO(response.content)).get_sheet_by_index(0).iter_rows())
    assert rows[0][:3] == ["日志主键", "操作模块", "业务类型"]
    assert [row[1] for row in rows[1:]] == ["角色管理"]
    assert rows[1][2] == "删除"
    assert rows[1][13] == "成功"


def test_a_normal_account_cannot_reach_the_management_endpoints(
    wired_client: TestClient, v1_prefix: str
) -> None:
    app.dependency_overrides[get_current_session] = lambda: as_user(NORMAL_USER_ID)

    response = wired_client.get(f"{v1_prefix}/monitor/operlog/list")

    assert response.status_code == 403
