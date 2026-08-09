"""套餐那八条接口，从 HTTP 打到 sqlite。

**这个测试自己建 app。** 租户路由只在 `TENANT_ENABLED` 打开时挂进 `app.main.app`，而那个判断
在 import 期就跑完了，测试改不动。

守卫用真的：会话替身是超管本人（库里有那一行）并且带着通配权限，所以 `SuperAdminDep` 和
`require_perm` 两道都真跑了一遍。少挂一道的话这里不会报错，得靠 test_router_guards 那类用例
去盯，但至少能保证挂上的这两道不挡住正常请求。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fakeredis import FakeServer
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.api.exception_handlers import register_exception_handlers
from app.config import get_settings
from app.core.excel import XLSX_MEDIA_TYPE
from app.core.exceptions import register_error_mappings
from app.core.operlog import set_recorder
from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base, session_scope
from app.infra.db.mixins import DelFlag
from app.infra.redis import get_redis_client
from app.modules.auth.dependencies import get_current_session
from app.modules.auth.session import AuthSession
from app.modules.dict.models import DictData, DictType
from app.modules.tenant.api.v1.routes import router as tenant_router
from app.modules.tenant.exceptions import TENANT_ERROR_MAPPINGS
from app.modules.tenant.models import Tenant, TenantPackage
from app.modules.user.constants import SUPER_ADMIN_ID
from app.modules.user.models import User
from app.shared.enums import Status
from tests.infra.redis.conftest import FakePrefixedRedis

PACKAGE_URL = "/system/tenant/package"


@pytest.fixture(scope="module", autouse=True)
def error_mappings() -> None:
    """自建的 app 不走 main.py，领域异常的映射表得自己登记，否则 409 会变成没有信封的 500。"""
    register_error_mappings(TENANT_ERROR_MAPPINGS)


@pytest.fixture(autouse=True)
def fresh_recorder() -> Iterator[None]:
    """每个用例换一个操作日志采集器：它的队列绑在创建时那个事件循环上。"""
    set_recorder(None)

    yield

    set_recorder(None)


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """文件库而不是 :memory:：请求跑在 TestClient 自己的事件循环里，内存库的连接一还回去数据
    就没了。建表和铺数据用同步引擎，免得在两个事件循环之间传连接。
    """
    path = tmp_path / "tenant-package-routes.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(
            [
                User(id=SUPER_ADMIN_ID, tenant_id=DEFAULT_TENANT_ID, username="admin"),
                TenantPackage(id=1, package_name="标准版", menu_ids="1,2"),
                TenantPackage(id=2, package_name="旗舰版", status=Status.DISABLED),
                DictType(
                    id=1,
                    tenant_id=DEFAULT_TENANT_ID,
                    dict_name="系统开关",
                    dict_type="sys_normal_disable",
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


def as_super_admin() -> AuthSession:
    now = datetime.now(UTC)
    return AuthSession(
        user_id=SUPER_ADMIN_ID,
        tenant_id=DEFAULT_TENANT_ID,
        username="admin",
        nickname="Admin",
        issued_at=now,
        expires_at=now + timedelta(minutes=30),
        refresh_digest="digest",
        # 超管手里那条通配符，`require_perm` 靠它放行，见 permission/matcher.py。
        permissions=["*:*:*"],
    )


@pytest.fixture
def client(db_path: Path) -> Iterator[TestClient]:
    # NullPool：连接不进池，就不会有连接活到事件循环结束之后
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    redis = FakePrefixedRedis(server=FakeServer(), key_prefix="test", decode_responses=True)

    built = FastAPI()
    built.include_router(tenant_router, prefix=f"{get_settings().api_prefix}/v1")
    register_exception_handlers(built)
    built.dependency_overrides[session_scope] = override_session
    built.dependency_overrides[get_current_session] = as_super_admin
    built.dependency_overrides[get_redis_client] = lambda: redis

    with TestClient(built) as opened:
        yield opened


def a_body(**overrides: object) -> dict[str, Any]:
    body: dict[str, Any] = {"packageName": "入门版", "menuIds": [3, 4], "remark": "试用"}
    return body | overrides


def row_of(db_path: Path, package_id: int) -> TenantPackage | None:
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        row = session.get(TenantPackage, package_id)
        session.expunge_all()
    engine.dispose()
    return row


# --- 查询 -------------------------------------------------------------------


def test_the_list_comes_back_paginated(client: TestClient, v1_prefix: str) -> None:
    response = client.get(f"{v1_prefix}{PACKAGE_URL}/list", params={"packageName": "标准"})

    assert response.status_code == 200, response.text
    page = response.json()["data"]
    assert (page["total"], [row["packageName"] for row in page["records"]]) == (1, ["标准版"])


def test_the_list_hands_back_menu_ids_as_numbers(client: TestClient, v1_prefix: str) -> None:
    """RuoYi 回的是逗号串，这里回数组，前端不用每处自己 split。"""
    response = client.get(f"{v1_prefix}{PACKAGE_URL}/list")

    records = response.json()["data"]["records"]

    assert next(row["menuIds"] for row in records if row["packageId"] == 1) == [1, 2]


def test_the_dropdown_only_offers_enabled_packages(client: TestClient, v1_prefix: str) -> None:
    response = client.get(f"{v1_prefix}{PACKAGE_URL}/selectList")

    assert response.status_code == 200, response.text
    assert response.json()["data"] == [{"packageId": 1, "packageName": "标准版"}]


def test_the_detail_path_is_not_swallowed_by_the_fixed_ones(
    client: TestClient, v1_prefix: str
) -> None:
    """`/list` 和 `/selectList` 都声明在 `/{package_id}` 前面，反过来的话它们一律 422。"""
    response = client.get(f"{v1_prefix}{PACKAGE_URL}/1")

    assert response.status_code == 200, response.text
    assert response.json()["data"]["packageName"] == "标准版"


def test_an_unknown_package_is_a_404(client: TestClient, v1_prefix: str) -> None:
    response = client.get(f"{v1_prefix}{PACKAGE_URL}/404")

    assert response.status_code == 404


def test_export_returns_an_xlsx_stream(client: TestClient, v1_prefix: str) -> None:
    response = client.post(f"{v1_prefix}{PACKAGE_URL}/export")

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == XLSX_MEDIA_TYPE


# --- 写入 -------------------------------------------------------------------


def test_creating_returns_201_with_the_new_row(client: TestClient, v1_prefix: str) -> None:
    response = client.post(f"{v1_prefix}{PACKAGE_URL}", json=a_body())

    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert (data["packageName"], data["menuIds"]) == ("入门版", [3, 4])


def test_a_duplicate_name_is_a_409(client: TestClient, v1_prefix: str) -> None:
    response = client.post(f"{v1_prefix}{PACKAGE_URL}", json=a_body(packageName="标准版"))

    assert response.status_code == 409, response.text


def test_too_many_menu_ids_are_refused_before_the_column_truncates(
    client: TestClient, v1_prefix: str
) -> None:
    """放过去的话 MySQL 非严格模式会静默截断，接口回"新增成功"而套餐里少了几个菜单。"""
    response = client.post(f"{v1_prefix}{PACKAGE_URL}", json=a_body(menuIds=list(range(1, 2000))))

    assert response.status_code == 422


def test_updating_replaces_the_menu_list(client: TestClient, v1_prefix: str, db_path: Path) -> None:
    body = a_body(packageId=1, packageName="标准版", menuIds=[9])

    response = client.put(f"{v1_prefix}{PACKAGE_URL}", json=body)

    assert response.status_code == 200, response.text
    row = row_of(db_path, 1)
    assert row is not None and row.menu_ids == "9"


def test_changing_the_status_leaves_the_menus_alone(client: TestClient, v1_prefix: str) -> None:
    response = client.put(
        f"{v1_prefix}{PACKAGE_URL}/changeStatus", json={"packageId": 1, "status": "1"}
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert (data["status"], data["menuIds"]) == ("1", [1, 2])


def test_deleting_soft_deletes_the_rows(client: TestClient, v1_prefix: str, db_path: Path) -> None:
    response = client.delete(f"{v1_prefix}{PACKAGE_URL}/1,2")

    assert response.status_code == 200, response.text
    rows = [row_of(db_path, package_id) for package_id in (1, 2)]
    assert [row.del_flag for row in rows if row is not None] == [DelFlag.DELETED] * 2


def test_deleting_a_package_a_tenant_still_holds_is_a_409(
    client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        session.add(Tenant(id=9, tenant_id="000009", company_name="蓝天科技", package_id=1))
        session.commit()
    engine.dispose()

    response = client.delete(f"{v1_prefix}{PACKAGE_URL}/1")

    assert response.status_code == 409, response.text
    row = row_of(db_path, 1)
    assert row is not None and row.del_flag == DelFlag.EXISTS


def test_an_id_list_longer_than_the_cap_is_refused(client: TestClient, v1_prefix: str) -> None:
    """超了就拒，不静默截断——截断之后接口回的是"删除成功"，而勾中的套餐还有一半在列表里。"""
    ids = ",".join(str(one) for one in range(1, 200))

    response = client.delete(f"{v1_prefix}{PACKAGE_URL}/{ids}")

    assert response.status_code == 422
