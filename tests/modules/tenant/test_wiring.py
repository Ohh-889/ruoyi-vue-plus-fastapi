"""装配的冒烟测试：真的走一遍 HTTP → 五个上下文 → sqlite。

test_admin_service.py 把那五个开通入口换成了替身，各模块自己的 provisioning 测试又只验自己
那一段，两边都验不到 `api/deps.py` 那几根线：少接一个、或者把字典和参数的实现接反了，它们
照样全绿。开通一家能登进去的租户恰恰是这个模块唯一要做对的事，所以这里从 HTTP 打到库。

**这个测试自己建 app。** 租户路由只在 `TENANT_ENABLED` 打开时挂进 `app.main.app`，而那个
判断在 import 期就跑完了，测试改不动。自己 include 一遍等于把"路由长什么样"和"什么时候挂"
分开验，后者由 tests/api/v1/test_tenant_router_mounting.py 盯着。

租户隔离的监听器要手动装：生产里它由 lifespan 在 `TENANT_ENABLED` 打开时装上，而开通的每一
步都靠它把 `tenant_id` 填成新租户。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fakeredis import FakeServer
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.api.exception_handlers import register_exception_handlers
from app.config import get_settings
from app.core.exceptions import register_error_mappings
from app.core.operlog import set_recorder
from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base, session_scope
from app.infra.db.scoping import install_tenant_scoping, uninstall_orm_scoping
from app.infra.redis import get_redis_client
from app.modules.auth.dependencies import get_current_session
from app.modules.auth.session import AuthSession
from app.modules.config.models import Config
from app.modules.dept.models import Dept
from app.modules.dict.models import DictData, DictType
from app.modules.menu.constants import ALL_PERMISSIONS
from app.modules.role.constants import TENANT_ADMIN_ROLE_KEY
from app.modules.role.models import Role, RoleMenu
from app.modules.tenant.api.v1.routes import router as tenant_router
from app.modules.tenant.exceptions import TENANT_ERROR_MAPPINGS
from app.modules.tenant.models import Tenant, TenantPackage
from app.modules.user.constants import SUPER_ADMIN_ID
from app.modules.user.models import User, UserRole
from tests.encrypted_client import post_encrypted
from tests.infra.redis.conftest import FakePrefixedRedis

NORMAL_USER_ID = 7
PACKAGE_ID = 1
PACKAGE_MENU_IDS = [1, 2, 3]


@pytest.fixture(scope="module", autouse=True)
def error_mappings() -> None:
    """自建的 app 不走 main.py，领域异常的映射表得自己登记，否则 409 会变成没有信封的 500。"""
    register_error_mappings(TENANT_ERROR_MAPPINGS)


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """文件库而不是 :memory:。

    请求跑在 TestClient 自己的事件循环里，内存库的连接一还回去数据就没了，也没法从外面读出来
    断言。建表和铺数据用同步引擎，免得在两个事件循环之间传连接。
    """
    path = tmp_path / "tenant-wiring.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(
            [
                User(id=SUPER_ADMIN_ID, tenant_id=DEFAULT_TENANT_ID, username="admin"),
                User(id=NORMAL_USER_ID, tenant_id=DEFAULT_TENANT_ID, username="alice"),
                Tenant(id=1, tenant_id=DEFAULT_TENANT_ID, company_name="管理组"),
                TenantPackage(
                    id=PACKAGE_ID,
                    package_name="标准版",
                    menu_ids=",".join(str(menu_id) for menu_id in PACKAGE_MENU_IDS),
                ),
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
                Config(
                    id=1,
                    tenant_id=DEFAULT_TENANT_ID,
                    config_name="账号初始密码",
                    config_key="sys.user.initPassword",
                    config_value="123456",
                ),
            ]
        )
        session.commit()
    engine.dispose()
    return path


def as_user(user_id: int, *permissions: str) -> AuthSession:
    """一条会话。不给权限码就是个连列表都看不到的普通账号。"""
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
def tenant_enabled(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """按多租户部署跑。

    生产里这个开关同时决定路由挂不挂、隔离监听器装不装、动态租户生不生效；关着的时候
    `DynamicTenantService` 整个是空操作。不打开的话切租户那几条用例验的是"什么都没发生"。

    `get_settings` 带 lru_cache，改完环境变量要把它清掉，用完再清一次还给别的用例。
    """
    monkeypatch.setenv("TENANT_ENABLED", "true")
    get_settings.cache_clear()

    yield

    monkeypatch.undo()
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def fresh_recorder() -> Iterator[None]:
    """每个用例换一个操作日志采集器。

    它的队列绑在创建时那个事件循环上，而每个 TestClient 各起一个循环，留着上一个用例的会让
    消费协程一起来就报 "bound to a different event loop"。
    """
    set_recorder(None)

    yield

    set_recorder(None)


@pytest.fixture
def tenant_app(db_path: Path, tenant_enabled: None) -> Iterator[FastAPI]:
    # NullPool：连接不进池，就不会有连接活到事件循环结束之后
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    redis = FakePrefixedRedis(
        server=FakeServer(), key_prefix="test", tenant_aware=True, decode_responses=True
    )

    built = FastAPI()
    built.include_router(tenant_router, prefix=f"{get_settings().api_prefix}/v1")
    register_exception_handlers(built)
    built.dependency_overrides[session_scope] = override_session
    built.dependency_overrides[get_current_session] = lambda: as_user(
        SUPER_ADMIN_ID, ALL_PERMISSIONS
    )
    built.dependency_overrides[get_redis_client] = lambda: redis

    install_tenant_scoping()

    yield built

    # 监听器挂在 Session 类上是全进程生效的，不卸干净别的用例也开始被补条件
    uninstall_orm_scoping()


@pytest.fixture
def wired(tenant_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(tenant_app) as test_client:
        yield test_client


def rows_of[T](db_path: Path, model: type[T]) -> list[T]:
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        rows = list(session.scalars(select(model)).all())
    engine.dispose()
    return rows


def create_tenant(wired: TestClient, v1_prefix: str, **overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "contactUserName": "张三",
        "contactPhone": "13800000000",
        "companyName": "蓝天科技",
        "username": "bluesky",
        "password": "secret123",
        "packageId": PACKAGE_ID,
    }
    response = post_encrypted(wired, f"{v1_prefix}/system/tenant", body | overrides)
    return {"status": response.status_code, "text": response.text, "json": response.json()}


def test_creating_a_tenant_provisions_everything_it_needs_to_log_in(
    wired: TestClient, v1_prefix: str, db_path: Path
) -> None:
    """一条请求要落下租户、部门、角色、账号四样，少一样这家租户就是谁都进不去的空壳。"""
    result = create_tenant(wired, v1_prefix)

    assert result["status"] == 201, result["text"]
    tenant_id = result["json"]["data"]["tenantId"]  # type: ignore[index]

    depts = [row for row in rows_of(db_path, Dept) if row.tenant_id == tenant_id]
    roles = [row for row in rows_of(db_path, Role) if row.tenant_id == tenant_id]
    users = [row for row in rows_of(db_path, User) if row.tenant_id == tenant_id]

    assert [row.dept_name for row in depts] == ["蓝天科技"]
    assert [row.role_key for row in roles] == [TENANT_ADMIN_ROLE_KEY]
    assert [row.username for row in users] == ["bluesky"]


def test_the_new_admin_is_bound_to_the_new_role_and_dept(
    wired: TestClient, v1_prefix: str, db_path: Path
) -> None:
    result = create_tenant(wired, v1_prefix)
    tenant_id = result["json"]["data"]["tenantId"]  # type: ignore[index]

    dept = next(row for row in rows_of(db_path, Dept) if row.tenant_id == tenant_id)
    role = next(row for row in rows_of(db_path, Role) if row.tenant_id == tenant_id)
    user = next(row for row in rows_of(db_path, User) if row.tenant_id == tenant_id)

    assert user.dept_id == dept.id
    assert dept.leader == user.id
    assert [(row.user_id, row.role_id) for row in rows_of(db_path, UserRole)] == [
        (user.id, role.id)
    ]


def test_the_admin_role_carries_the_packages_menus(
    wired: TestClient, v1_prefix: str, db_path: Path
) -> None:
    result = create_tenant(wired, v1_prefix)
    tenant_id = result["json"]["data"]["tenantId"]  # type: ignore[index]

    role = next(row for row in rows_of(db_path, Role) if row.tenant_id == tenant_id)
    bound = [row.menu_id for row in rows_of(db_path, RoleMenu) if row.role_id == role.id]

    assert sorted(bound) == PACKAGE_MENU_IDS


def test_the_new_tenant_gets_its_own_copy_of_the_dicts_and_configs(
    wired: TestClient, v1_prefix: str, db_path: Path
) -> None:
    """没有这一步，新租户的下拉框全是空的，参数配置也一条都读不到。"""
    result = create_tenant(wired, v1_prefix)
    tenant_id = result["json"]["data"]["tenantId"]  # type: ignore[index]

    types = [row.dict_type for row in rows_of(db_path, DictType) if row.tenant_id == tenant_id]
    data = [row.dict_value for row in rows_of(db_path, DictData) if row.tenant_id == tenant_id]
    keys = [row.config_key for row in rows_of(db_path, Config) if row.tenant_id == tenant_id]

    assert types == ["sys_normal_disable"]
    assert data == ["0"]
    assert keys == ["sys.user.initPassword"]


def test_the_admins_password_is_stored_hashed(
    wired: TestClient, v1_prefix: str, db_path: Path
) -> None:
    result = create_tenant(wired, v1_prefix)
    tenant_id = result["json"]["data"]["tenantId"]  # type: ignore[index]

    user = next(row for row in rows_of(db_path, User) if row.tenant_id == tenant_id)

    assert user.password != "secret123"
    assert user.password.startswith("$2")


def test_a_taken_company_name_is_refused_and_nothing_is_provisioned(
    wired: TestClient, v1_prefix: str, db_path: Path
) -> None:
    """中途失败要连租户行一起回滚，否则留下一家建了一半、又占着企业名称的租户。"""
    create_tenant(wired, v1_prefix)

    result = create_tenant(wired, v1_prefix)

    assert result["status"] == 409, result["text"]
    assert result["json"]["msg"] == "企业名称已存在"  # type: ignore[index]
    assert len(rows_of(db_path, Tenant)) == 2


def test_an_unknown_package_leaves_no_tenant_behind(
    wired: TestClient, v1_prefix: str, db_path: Path
) -> None:
    result = create_tenant(wired, v1_prefix, packageId=999)

    assert result["status"] == 404, result["text"]
    assert len(rows_of(db_path, Tenant)) == 1


def test_the_management_tenant_cannot_be_deleted(
    wired: TestClient, v1_prefix: str, db_path: Path
) -> None:
    response = wired.delete(f"{v1_prefix}/system/tenant/1")

    assert response.status_code == 403, response.text
    assert [row.del_flag for row in rows_of(db_path, Tenant)] == ["0"]


def test_a_normal_account_cannot_reach_the_management_endpoints(
    tenant_app: FastAPI, wired: TestClient, v1_prefix: str
) -> None:
    tenant_app.dependency_overrides[get_current_session] = lambda: as_user(NORMAL_USER_ID)

    response = wired.get(f"{v1_prefix}/system/tenant/list")

    assert response.status_code == 403


def test_the_codes_alone_do_not_open_the_tenant_endpoints(
    tenant_app: FastAPI, wired: TestClient, v1_prefix: str
) -> None:
    """租户管理卡的是"是不是平台方"这个身份，权限码配得再全也进不去。

    这一条和下面那条一起，把两道门分开验：只验一道的话，另一道漏挂了测试仍然全绿。
    """
    tenant_app.dependency_overrides[get_current_session] = lambda: as_user(
        NORMAL_USER_ID, ALL_PERMISSIONS
    )

    response = wired.get(f"{v1_prefix}/system/tenant/list")

    assert response.status_code == 403


def test_the_super_admin_still_needs_the_tenant_codes(
    tenant_app: FastAPI, wired: TestClient, v1_prefix: str
) -> None:
    """反过来也一样：是超管但没配这组码，一样 403。RuoYi 那边两个注解也是各判各的。"""
    tenant_app.dependency_overrides[get_current_session] = lambda: as_user(
        SUPER_ADMIN_ID, "system:user:list"
    )

    response = wired.get(f"{v1_prefix}/system/tenant/list")

    assert response.status_code == 403


def test_switching_and_clearing_the_dynamic_tenant_round_trips(
    wired: TestClient, v1_prefix: str, db_path: Path
) -> None:
    created = create_tenant(wired, v1_prefix)
    tenant_id = created["json"]["data"]["tenantId"]  # type: ignore[index]

    switched = wired.get(f"{v1_prefix}/system/tenant/dynamic/{tenant_id}")
    cleared = wired.get(f"{v1_prefix}/system/tenant/dynamic/clear")

    assert (switched.status_code, cleared.status_code) == (200, 200)


def test_clear_is_not_swallowed_by_the_tenant_id_route(wired: TestClient, v1_prefix: str) -> None:
    """`clear` 长得就像一个租户编号，声明顺序反了的话它会被当成编号传进去。"""
    response = wired.get(f"{v1_prefix}/system/tenant/dynamic/clear")

    assert response.status_code == 200, response.text


def test_switching_to_an_unknown_tenant_is_refused(wired: TestClient, v1_prefix: str) -> None:
    response = wired.get(f"{v1_prefix}/system/tenant/dynamic/999999")

    assert response.status_code == 400, response.text


def test_syncing_dicts_reaches_the_tenants_that_are_missing_entries(
    wired: TestClient, v1_prefix: str, db_path: Path
) -> None:
    """建租户之后默认租户又多了一项字典，同步要把它补进已有的租户。"""
    created = create_tenant(wired, v1_prefix)
    tenant_id = created["json"]["data"]["tenantId"]  # type: ignore[index]
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        session.add(
            DictData(
                tenant_id=DEFAULT_TENANT_ID,
                dict_sort=2,
                dict_label="停用",
                dict_value="1",
                dict_type="sys_normal_disable",
            )
        )
        session.commit()
    engine.dispose()

    response = wired.get(f"{v1_prefix}/system/tenant/syncTenantDict")

    assert response.status_code == 200, response.text
    values = [row.dict_value for row in rows_of(db_path, DictData) if row.tenant_id == tenant_id]
    assert sorted(values) == ["0", "1"]


def test_syncing_configs_reaches_the_tenants_that_are_missing_keys(
    wired: TestClient, v1_prefix: str, db_path: Path
) -> None:
    created = create_tenant(wired, v1_prefix)
    tenant_id = created["json"]["data"]["tenantId"]  # type: ignore[index]
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        session.add(
            Config(
                tenant_id=DEFAULT_TENANT_ID,
                config_name="皮肤",
                config_key="sys.index.skinName",
                config_value="skin-blue",
            )
        )
        session.commit()
    engine.dispose()

    response = wired.get(f"{v1_prefix}/system/tenant/syncTenantConfig")

    assert response.status_code == 200, response.text
    keys = [row.config_key for row in rows_of(db_path, Config) if row.tenant_id == tenant_id]
    assert sorted(keys) == ["sys.index.skinName", "sys.user.initPassword"]


def test_syncing_a_package_rewrites_the_admin_roles_menus(
    wired: TestClient, v1_prefix: str, db_path: Path
) -> None:
    created = create_tenant(wired, v1_prefix)
    tenant_id = created["json"]["data"]["tenantId"]  # type: ignore[index]
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        session.add(TenantPackage(id=2, package_name="精简版", menu_ids="1"))
        session.commit()
    engine.dispose()

    response = wired.get(
        f"{v1_prefix}/system/tenant/syncTenantPackage",
        params={"tenantId": tenant_id, "packageId": 2},
    )

    assert response.status_code == 200, response.text
    role = next(row for row in rows_of(db_path, Role) if row.tenant_id == tenant_id)
    bound = [row.menu_id for row in rows_of(db_path, RoleMenu) if row.role_id == role.id]
    assert bound == [1]


def test_the_list_still_shows_every_tenant_after_switching(
    wired: TestClient, v1_prefix: str
) -> None:
    """切过去之后租户列表要照样是全量的，否则超管切进去就再也切不回来了。"""
    created = create_tenant(wired, v1_prefix)
    tenant_id = created["json"]["data"]["tenantId"]  # type: ignore[index]
    wired.get(f"{v1_prefix}/system/tenant/dynamic/{tenant_id}")

    listed = wired.get(f"{v1_prefix}/system/tenant/list")

    assert listed.status_code == 200, listed.text
    assert listed.json()["data"]["total"] == 2
