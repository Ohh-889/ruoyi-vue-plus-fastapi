"""装配的冒烟测试：真的走一遍 HTTP → dict → sqlite + redis。

test_router.py 把两个 service 都换成了替身，test_service.py 自己 new 出对象，两边都验不到
api/deps.py 那几根线：少接一个仓储、或者两个 service 拿到的不是同一份缓存，它们照样全绿。

只有认证被换掉，缓存用 fakeredis，其余都是真实实现。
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
from app.modules.dict.models import DictData, DictType
from app.modules.menu.constants import ALL_PERMISSIONS
from app.modules.user.constants import SUPER_ADMIN_ID
from app.modules.user.models import User
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis

NORMAL_USER_ID = 7
EXISTING_TYPE_ID = 1
EXISTING_DATA_CODE = 10


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """文件库而不是 :memory:。

    请求跑在 TestClient 自己的事件循环里，内存库的连接一还回去数据就没了，也没法从外面读出来
    断言。建表和铺数据用同步引擎，免得在两个事件循环之间传连接。
    """
    path = tmp_path / "dict-wiring.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(
            [
                User(id=SUPER_ADMIN_ID, tenant_id=DEFAULT_TENANT_ID, username="admin"),
                User(id=NORMAL_USER_ID, tenant_id=DEFAULT_TENANT_ID, username="alice"),
                DictType(
                    id=EXISTING_TYPE_ID,
                    tenant_id=DEFAULT_TENANT_ID,
                    dict_name="系统开关",
                    dict_type="sys_normal_disable",
                ),
                DictData(
                    id=EXISTING_DATA_CODE,
                    tenant_id=DEFAULT_TENANT_ID,
                    dict_type="sys_normal_disable",
                    dict_label="正常",
                    dict_value="0",
                    dict_sort=1,
                    list_class="primary",
                    is_default="Y",
                ),
                # 导出时"是否默认"那一列要靠它翻译成中文，走的是本模块自己的 data_of_type
                DictType(
                    id=2,
                    tenant_id=DEFAULT_TENANT_ID,
                    dict_name="系统是否",
                    dict_type="sys_yes_no",
                ),
                DictData(
                    id=20,
                    tenant_id=DEFAULT_TENANT_ID,
                    dict_type="sys_yes_no",
                    dict_label="是",
                    dict_value="Y",
                    dict_sort=1,
                ),
                DictData(
                    id=21,
                    tenant_id=DEFAULT_TENANT_ID,
                    dict_type="sys_yes_no",
                    dict_label="否",
                    dict_value="N",
                    dict_sort=2,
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
    server = FakeServer()

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    def override_redis() -> FakePrefixedRedis:
        # 每次请求新建客户端，但连的是同一个 fakeredis server：缓存要跨请求活着
        return FakePrefixedRedis(server=server, key_prefix=PREFIX, decode_responses=True)

    app.dependency_overrides[session_scope] = override_session
    app.dependency_overrides[get_redis_client] = override_redis
    app.dependency_overrides[get_current_session] = lambda: as_user(SUPER_ADMIN_ID, ALL_PERMISSIONS)

    yield client

    app.dependency_overrides.clear()


def data_in(db_path: Path, dict_type: str = "sys_normal_disable") -> list[DictData]:
    """库里某个类型下的字典数据。默认只看被测的那个类型，别把 sys_yes_no 那几条算进来。"""
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        rows = list(session.scalars(select(DictData).where(DictData.dict_type == dict_type)).all())
    engine.dispose()
    return rows


def test_the_real_chain_stores_dict_data_and_reads_it_back_by_type(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    created = wired_client.post(
        f"{v1_prefix}/system/dict/data",
        json={
            "dictType": "sys_normal_disable",
            "dictLabel": "停用",
            "dictValue": "1",
            "dictSort": 2,
            "listClass": "danger",
        },
    )

    assert created.status_code == 201, created.text
    assert {row.dict_label for row in data_in(db_path)} == {"正常", "停用"}

    listed = wired_client.get(f"{v1_prefix}/system/dict/data/type/sys_normal_disable")
    assert [row["dictLabel"] for row in listed.json()["data"]] == ["正常", "停用"]


def test_a_write_invalidates_what_an_earlier_request_cached(
    wired_client: TestClient, v1_prefix: str
) -> None:
    """两个 service 拿的不是同一份缓存的话，这里会读到那条已经删掉的数据。"""
    warmed = wired_client.get(f"{v1_prefix}/system/dict/data/type/sys_normal_disable")
    assert [row["dictLabel"] for row in warmed.json()["data"]] == ["正常"]

    wired_client.delete(f"{v1_prefix}/system/dict/data/{EXISTING_DATA_CODE}")

    again = wired_client.get(f"{v1_prefix}/system/dict/data/type/sys_normal_disable")
    assert again.json()["data"] == []


def test_renaming_a_type_moves_its_data_and_drops_the_old_cache(
    wired_client: TestClient, v1_prefix: str
) -> None:
    wired_client.get(f"{v1_prefix}/system/dict/data/type/sys_normal_disable")

    renamed = wired_client.put(
        f"{v1_prefix}/system/dict/type",
        json={"dictId": EXISTING_TYPE_ID, "dictName": "系统开关", "dictType": "sys_switch"},
    )

    assert renamed.status_code == 200, renamed.text
    moved = wired_client.get(f"{v1_prefix}/system/dict/data/type/sys_switch")
    stale = wired_client.get(f"{v1_prefix}/system/dict/data/type/sys_normal_disable")
    assert [row["dictLabel"] for row in moved.json()["data"]] == ["正常"]
    assert stale.json()["data"] == []


def test_a_type_that_still_has_data_cannot_be_deleted(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.delete(f"{v1_prefix}/system/dict/type/{EXISTING_TYPE_ID}")

    assert response.status_code == 409
    assert response.json()["msg"] == "字典类型下存在字典数据，不允许删除"
    assert len(data_in(db_path)) == 1


def test_data_under_a_type_nobody_created_is_refused(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.post(
        f"{v1_prefix}/system/dict/data",
        json={"dictType": "sys_typo", "dictLabel": "男", "dictValue": "0"},
    )

    assert response.status_code == 404
    assert response.json()["msg"] == "字典类型不存在"
    assert len(data_in(db_path)) == 1


def test_a_normal_account_can_read_dicts_but_not_manage_them(
    wired_client: TestClient, v1_prefix: str
) -> None:
    """每个登录用户都要按类型取字典；改字典是管理动作。"""
    app.dependency_overrides[get_current_session] = lambda: as_user(NORMAL_USER_ID)

    readable = wired_client.get(f"{v1_prefix}/system/dict/data/type/sys_normal_disable")
    manageable = wired_client.get(f"{v1_prefix}/system/dict/type/list")

    assert readable.status_code == 200
    assert manageable.status_code == 403


def test_the_export_walks_the_real_chain_and_translates_the_default_flag(
    wired_client: TestClient, v1_prefix: str
) -> None:
    """ "是否默认"那一列是从 sys_yes_no 真查出来的，替身把那根线遮住了。"""
    response = wired_client.post(
        f"{v1_prefix}/system/dict/data/export", params={"dictType": "sys_normal_disable"}
    )

    assert response.status_code == 200, response.text
    rows = list(load_workbook(BytesIO(response.content)).get_sheet_by_index(0).iter_rows())
    assert rows[0][:5] == ["字典编码", "字典排序", "字典标签", "字典键值", "字典类型"]
    assert [row[2] for row in rows[1:]] == ["正常"]
    assert rows[1][5] == "是"


def test_the_type_export_walks_the_real_chain(wired_client: TestClient, v1_prefix: str) -> None:
    response = wired_client.post(
        f"{v1_prefix}/system/dict/type/export", params={"dictType": "sys_normal"}
    )

    assert response.status_code == 200, response.text
    rows = list(load_workbook(BytesIO(response.content)).get_sheet_by_index(0).iter_rows())
    assert [row[2] for row in rows[1:]] == ["sys_normal_disable"]
