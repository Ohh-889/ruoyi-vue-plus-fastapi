"""装配的冒烟测试：真的走一遍 HTTP → config → sqlite + redis。

test_router.py 把 service 换成了替身，test_service.py 自己 new 出对象，两边都验不到
api/deps.py 那几根线：仓储、缓存接错，或者导出那一列的文案取不到字典，它们照样全绿。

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
from app.modules.config.constants import ConfigType
from app.modules.config.models import Config
from app.modules.dict.models import DictData, DictType
from app.modules.menu.constants import ALL_PERMISSIONS
from app.modules.user.constants import SUPER_ADMIN_ID
from app.modules.user.models import User
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis

NORMAL_USER_ID = 7
BUILTIN_CONFIG_ID = 1
CUSTOM_CONFIG_ID = 2


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """文件库而不是 :memory:。

    请求跑在 TestClient 自己的事件循环里，内存库的连接一还回去数据就没了，也没法从外面读出来
    断言。建表和铺数据用同步引擎，免得在两个事件循环之间传连接。
    """
    path = tmp_path / "config-wiring.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(
            [
                User(id=SUPER_ADMIN_ID, tenant_id=DEFAULT_TENANT_ID, username="admin"),
                User(id=NORMAL_USER_ID, tenant_id=DEFAULT_TENANT_ID, username="alice"),
                Config(
                    id=BUILTIN_CONFIG_ID,
                    tenant_id=DEFAULT_TENANT_ID,
                    config_name="账号初始密码",
                    config_key="sys.user.initPassword",
                    config_value="123456",
                    config_type=ConfigType.BUILTIN,
                ),
                Config(
                    id=CUSTOM_CONFIG_ID,
                    tenant_id=DEFAULT_TENANT_ID,
                    config_name="注册开关",
                    config_key="sys.account.registerUser",
                    config_value="false",
                    config_type=ConfigType.CUSTOM,
                ),
                # 导出时"系统内置"那一列要靠它翻译成中文，走的是 dict 模块的用例入口
                DictType(
                    id=6,
                    tenant_id=DEFAULT_TENANT_ID,
                    dict_name="系统是否",
                    dict_type="sys_yes_no",
                ),
                DictData(
                    id=12,
                    tenant_id=DEFAULT_TENANT_ID,
                    dict_type="sys_yes_no",
                    dict_label="是",
                    dict_value="Y",
                    dict_sort=1,
                ),
                DictData(
                    id=13,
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


def configs_in(db_path: Path) -> list[Config]:
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        rows = list(session.scalars(select(Config)).all())
    engine.dispose()
    return rows


def test_the_real_chain_stores_a_config_and_reads_it_back_by_key(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    created = wired_client.post(
        f"{v1_prefix}/system/config",
        json={"configName": "上传大小", "configKey": "sys.oss.maxSize", "configValue": "10"},
    )

    assert created.status_code == 201, created.text
    assert len(configs_in(db_path)) == 3

    read = wired_client.get(f"{v1_prefix}/system/config/configKey/sys.oss.maxSize")
    assert read.json()["data"] == "10"


def test_a_write_invalidates_what_an_earlier_request_cached(
    wired_client: TestClient, v1_prefix: str
) -> None:
    """service 和缓存接错的话，这里会读到那个已经改掉的旧值。"""
    warmed = wired_client.get(f"{v1_prefix}/system/config/configKey/sys.account.registerUser")
    assert warmed.json()["data"] == "false"

    wired_client.put(
        f"{v1_prefix}/system/config/updateByKey",
        json={"configKey": "sys.account.registerUser", "configValue": "true"},
    )

    again = wired_client.get(f"{v1_prefix}/system/config/configKey/sys.account.registerUser")
    assert again.json()["data"] == "true"


def test_a_builtin_config_cannot_be_deleted(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.delete(f"{v1_prefix}/system/config/{BUILTIN_CONFIG_ID}")

    assert response.status_code == 409
    assert response.json()["msg"] == "内置参数不允许删除"
    assert len(configs_in(db_path)) == 2


def test_a_duplicate_key_is_refused_by_the_use_case(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired_client.post(
        f"{v1_prefix}/system/config",
        json={
            "configName": "又一个初始密码",
            "configKey": "sys.user.initPassword",
            "configValue": "1",
        },
    )

    assert response.status_code == 409
    assert response.json()["msg"] == "参数键名已存在"
    assert len(configs_in(db_path)) == 2


def test_deleting_a_config_drops_the_value_an_earlier_request_cached(
    wired_client: TestClient, v1_prefix: str
) -> None:
    wired_client.get(f"{v1_prefix}/system/config/configKey/sys.account.registerUser")

    deleted = wired_client.delete(f"{v1_prefix}/system/config/{CUSTOM_CONFIG_ID}")

    assert deleted.status_code == 200, deleted.text
    again = wired_client.get(f"{v1_prefix}/system/config/configKey/sys.account.registerUser")
    assert again.json()["data"] == ""


def test_refreshing_the_cache_makes_a_direct_db_change_visible(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    """这个接口存在的理由就是"有人绕开接口直接改了库"。"""
    wired_client.get(f"{v1_prefix}/system/config/configKey/sys.account.registerUser")
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        session.get(Config, CUSTOM_CONFIG_ID).config_value = "true"  # type: ignore[union-attr]
        session.commit()
    engine.dispose()

    wired_client.delete(f"{v1_prefix}/system/config/refreshCache")

    again = wired_client.get(f"{v1_prefix}/system/config/configKey/sys.account.registerUser")
    assert again.json()["data"] == "true"


def test_a_normal_account_can_read_a_value_but_not_manage_configs(
    wired_client: TestClient, v1_prefix: str
) -> None:
    """前端要靠按键名读开关；改参数是管理动作。"""
    app.dependency_overrides[get_current_session] = lambda: as_user(NORMAL_USER_ID)

    readable = wired_client.get(f"{v1_prefix}/system/config/configKey/sys.user.initPassword")
    manageable = wired_client.get(f"{v1_prefix}/system/config/list")

    assert readable.status_code == 200
    assert manageable.status_code == 403


def test_the_export_walks_the_real_chain_and_translates_the_builtin_flag(
    wired_client: TestClient, v1_prefix: str
) -> None:
    """ "系统内置"那一列是从 sys_yes_no 真查出来的，替身把那根线遮住了。"""
    response = wired_client.post(
        f"{v1_prefix}/system/config/export", params={"configKey": "sys.user"}
    )

    assert response.status_code == 200, response.text
    rows = list(load_workbook(BytesIO(response.content)).get_sheet_by_index(0).iter_rows())
    assert [row[2] for row in rows[1:]] == ["sys.user.initPassword"]
    assert rows[1][4] == "是"
