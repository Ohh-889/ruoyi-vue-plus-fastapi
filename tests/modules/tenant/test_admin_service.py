"""租户管理的写用例。

五个上下文的开通入口在这里换成替身：它们各自的行为在自己模块的测试里验，这一层要验的是
编排——顺序对不对、哪些东西挡得住、失败时留不留下半个租户。
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import DEFAULT_TENANT_ID, get_current_tenant_id
from app.modules.tenant.dto import TenantCreation, TenantDraft
from app.modules.tenant.exceptions import (
    CompanyNameTaken,
    ManagementTenantProtected,
    TenantIdExhausted,
    TenantNotFound,
    TenantPackageNotFound,
    TenantRecordNotFound,
)
from app.modules.tenant.models import TenantPackage
from app.modules.tenant.provisioning import TenantProvisioner
from app.modules.tenant.repository import TenantPackageRepository, TenantRepository
from app.modules.tenant.service import TenantAdminService
from app.shared.enums import Status
from tests.modules.tenant.conftest import make_tenant

OTHER_TENANT = "000042"


@dataclass
class FakeDepts:
    """记下建部门时看到的租户上下文，编排把上下文切错了就在这里露馅。"""

    created: list[tuple[str | None, str]] = field(default_factory=list)
    leaders: list[tuple[int, int]] = field(default_factory=list)

    async def create_root_dept(self, dept_name: str) -> int:
        self.created.append((get_current_tenant_id(), dept_name))
        return 100

    async def set_leader(self, dept_id: int, user_id: int) -> None:
        self.leaders.append((dept_id, user_id))


@dataclass
class FakeRoles:
    created: list[tuple[str | None, int, list[int]]] = field(default_factory=list)
    resynced: list[tuple[str | None, list[int]]] = field(default_factory=list)

    async def create_tenant_admin(self, dept_id: int, menu_ids: Sequence[int]) -> int:
        self.created.append((get_current_tenant_id(), dept_id, list(menu_ids)))
        return 200

    async def resync_package_menus(self, menu_ids: Sequence[int]) -> None:
        self.resynced.append((get_current_tenant_id(), list(menu_ids)))


@dataclass
class FakeUsers:
    created: list[tuple[str | None, int, int, str]] = field(default_factory=list)

    async def create_tenant_admin(
        self, *, dept_id: int, role_id: int, username: str, password: str
    ) -> int:
        self.created.append((get_current_tenant_id(), dept_id, role_id, username))
        return 300


@dataclass
class FakeSeeding:
    calls: list[tuple[str, list[str]]] = field(default_factory=list)

    async def copy_missing(
        self, *, source_tenant_id: str, target_tenant_ids: Collection[str]
    ) -> set[str]:
        self.calls.append((source_tenant_id, list(target_tenant_ids)))
        return set(target_tenant_ids)


@dataclass
class Graph:
    """一次装配出来的整张对象图，用例要断言替身收到了什么。"""

    admin: TenantAdminService
    depts: FakeDepts
    roles: FakeRoles
    users: FakeUsers
    dicts: FakeSeeding
    configs: FakeSeeding


@pytest.fixture
def graph(session: AsyncSession) -> Graph:
    depts, roles, users = FakeDepts(), FakeRoles(), FakeUsers()
    dicts, configs = FakeSeeding(), FakeSeeding()
    provisioner = TenantProvisioner(
        depts, roles, users, dicts, configs, source_tenant_id=DEFAULT_TENANT_ID
    )
    admin = TenantAdminService(
        session,
        TenantRepository(session),
        TenantPackageRepository(session),
        provisioner,
        roles,
    )
    return Graph(admin, depts, roles, users, dicts, configs)


def a_draft(**overrides: object) -> TenantDraft:
    defaults: dict[str, object] = {
        "contact_user_name": "张三",
        "contact_phone": "13800000000",
        "company_name": "蓝天科技",
    }
    return TenantDraft(**(defaults | overrides))  # type: ignore[arg-type]


def a_creation(**overrides: object) -> TenantCreation:
    return TenantCreation(
        draft=a_draft(**overrides),
        package_id=1,
        username="bluesky",
        password="secret123",
    )


async def a_package(session: AsyncSession, package_id: int = 1, menu_ids: str = "1,2,3") -> None:
    session.add(TenantPackage(id=package_id, package_name="标准版", menu_ids=menu_ids))
    await session.commit()


async def a_tenant(session: AsyncSession, **overrides: object) -> None:
    session.add(make_tenant(**overrides))  # type: ignore[arg-type]
    await session.commit()


# --- 新增 -------------------------------------------------------------------


async def test_creating_a_tenant_generates_a_six_digit_id(
    session: AsyncSession, graph: Graph
) -> None:
    await a_package(session)

    view = await graph.admin.create(a_creation())

    assert len(view.tenant_id) == 6
    assert view.tenant_id.isdigit()


async def test_provisioning_runs_inside_the_new_tenants_scope(
    session: AsyncSession, graph: Graph
) -> None:
    """部门、角色、账号必须落在新租户名下。切错上下文的话它们会建进超管自己的租户。"""
    await a_package(session)

    view = await graph.admin.create(a_creation())

    assert graph.depts.created == [(view.tenant_id, "蓝天科技")]
    assert graph.roles.created == [(view.tenant_id, 100, [1, 2, 3])]
    assert graph.users.created == [(view.tenant_id, 100, 200, "bluesky")]


async def test_the_new_admin_becomes_the_root_depts_leader(
    session: AsyncSession, graph: Graph
) -> None:
    await a_package(session)

    await graph.admin.create(a_creation())

    assert graph.depts.leaders == [(100, 300)]


async def test_a_new_tenant_gets_the_default_tenants_dicts_and_configs(
    session: AsyncSession, graph: Graph
) -> None:
    await a_package(session)

    view = await graph.admin.create(a_creation())

    assert graph.dicts.calls == [(DEFAULT_TENANT_ID, [view.tenant_id])]
    assert graph.configs.calls == [(DEFAULT_TENANT_ID, [view.tenant_id])]


async def test_creating_rejects_a_company_name_that_is_taken(
    session: AsyncSession, graph: Graph
) -> None:
    await a_package(session)
    await a_tenant(session, company_name="蓝天科技")

    with pytest.raises(CompanyNameTaken):
        await graph.admin.create(a_creation())


async def test_creating_rejects_an_unknown_package(session: AsyncSession, graph: Graph) -> None:
    with pytest.raises(TenantPackageNotFound):
        await graph.admin.create(a_creation())


async def test_nothing_is_provisioned_when_the_package_is_missing(
    session: AsyncSession, graph: Graph
) -> None:
    """套餐要在建任何东西之前查掉，否则失败时留下一个没有角色、谁都进不去的租户。"""
    with pytest.raises(TenantPackageNotFound):
        await graph.admin.create(a_creation())

    assert graph.depts.created == []


async def test_generating_an_id_gives_up_after_repeated_collisions(
    session: AsyncSession, graph: Graph, monkeypatch: pytest.MonkeyPatch
) -> None:
    """一百万个取值里连撞十次说明租户数已经和取值空间同量级，再随机下去只会更慢。"""
    await a_package(session)
    await a_tenant(session, tenant_id="000007", company_name="别家")
    monkeypatch.setattr(
        "app.modules.tenant.service.tenant_admin_service.secrets.randbelow", lambda _upper: 7
    )

    with pytest.raises(TenantIdExhausted):
        await graph.admin.create(a_creation())


# --- 修改与状态 -------------------------------------------------------------


async def test_updating_leaves_the_tenant_id_and_package_alone(
    session: AsyncSession, graph: Graph
) -> None:
    await a_tenant(session, id=2, tenant_id=OTHER_TENANT, company_name="旧名", package_id=5)

    view = await graph.admin.update(2, a_draft(company_name="新名"))

    assert (view.company_name, view.tenant_id, view.package_id) == ("新名", OTHER_TENANT, 5)


async def test_updating_the_management_tenant_is_refused(
    session: AsyncSession, graph: Graph
) -> None:
    await a_tenant(session, id=2, tenant_id=DEFAULT_TENANT_ID, company_name="管理组")

    with pytest.raises(ManagementTenantProtected):
        await graph.admin.update(2, a_draft())


async def test_updating_an_unknown_tenant_is_a_not_found(
    session: AsyncSession, graph: Graph
) -> None:
    with pytest.raises(TenantRecordNotFound):
        await graph.admin.update(99, a_draft())


async def test_disabling_the_management_tenant_is_refused(
    session: AsyncSession, graph: Graph
) -> None:
    """停掉管理租户等于让全平台的人都登不进后台。"""
    await a_tenant(session, id=2, tenant_id=DEFAULT_TENANT_ID, company_name="管理组")

    with pytest.raises(ManagementTenantProtected):
        await graph.admin.change_status(2, Status.DISABLED)


async def test_status_change_persists(session: AsyncSession, graph: Graph) -> None:
    await a_tenant(session, id=2, tenant_id=OTHER_TENANT, company_name="蓝天科技")

    view = await graph.admin.change_status(2, Status.DISABLED)

    assert view.status == Status.DISABLED


# --- 删除 -------------------------------------------------------------------


async def test_deleting_marks_the_rows_deleted(session: AsyncSession, graph: Graph) -> None:
    await a_tenant(session, id=2, tenant_id=OTHER_TENANT, company_name="蓝天科技")

    await graph.admin.delete([2])

    assert await TenantRepository(session).find_by_id(2) is None


async def test_a_deleted_tenants_id_is_never_handed_out_again(
    session: AsyncSession, graph: Graph
) -> None:
    """回收编号会让新租户第一次查询就读到上一家的全部数据。"""
    await a_tenant(session, id=2, tenant_id=OTHER_TENANT, company_name="蓝天科技")

    await graph.admin.delete([2])

    assert OTHER_TENANT in await TenantRepository(session).all_tenant_ids()


async def test_deleting_the_management_tenant_is_refused(
    session: AsyncSession, graph: Graph
) -> None:
    await a_tenant(session, id=1, tenant_id=DEFAULT_TENANT_ID, company_name="管理组")

    with pytest.raises(ManagementTenantProtected):
        await graph.admin.delete([1])


async def test_the_management_tenant_cancels_the_whole_batch(
    session: AsyncSession, graph: Graph
) -> None:
    """管理租户排在后面时，前面几家也不能被标成删除——不能靠"会话没提交"来兜这一条。"""
    await a_tenant(session, id=2, tenant_id=OTHER_TENANT, company_name="蓝天科技")
    await a_tenant(session, id=1, tenant_id=DEFAULT_TENANT_ID, company_name="管理组")

    with pytest.raises(ManagementTenantProtected):
        await graph.admin.delete([2, 1])

    assert await TenantRepository(session).find_by_id(2) is not None


async def test_one_missing_id_cancels_the_whole_batch(session: AsyncSession, graph: Graph) -> None:
    """批量删是从列表页勾出来的，静默跳过会让操作者以为自己删掉了别的东西。"""
    await a_tenant(session, id=2, tenant_id=OTHER_TENANT, company_name="蓝天科技")

    with pytest.raises(TenantRecordNotFound):
        await graph.admin.delete([2, 99])

    assert await TenantRepository(session).find_by_id(2) is not None


# --- 三条同步 ---------------------------------------------------------------


async def test_syncing_a_package_recalculates_menus_in_that_tenant(
    session: AsyncSession, graph: Graph
) -> None:
    await a_package(session, menu_ids="4,5")
    await a_tenant(session, id=2, tenant_id=OTHER_TENANT, company_name="蓝天科技")

    await graph.admin.sync_package(OTHER_TENANT, 1)

    assert graph.roles.resynced == [(OTHER_TENANT, [4, 5])]


async def test_syncing_a_package_for_an_unknown_tenant_is_refused(
    session: AsyncSession, graph: Graph
) -> None:
    await a_package(session)

    with pytest.raises(TenantNotFound):
        await graph.admin.sync_package("999999", 1)


async def test_dict_sync_skips_the_source_and_disabled_tenants(
    session: AsyncSession, graph: Graph
) -> None:
    await a_tenant(session, id=1, tenant_id=DEFAULT_TENANT_ID, company_name="管理组")
    await a_tenant(session, id=2, tenant_id=OTHER_TENANT, company_name="蓝天科技")
    await a_tenant(session, id=3, tenant_id="000043", company_name="停用的", status=Status.DISABLED)

    await graph.admin.sync_dicts()

    assert graph.dicts.calls == [(DEFAULT_TENANT_ID, [OTHER_TENANT])]


async def test_config_sync_uses_the_same_targets_as_dict_sync(
    session: AsyncSession, graph: Graph
) -> None:
    await a_tenant(session, id=1, tenant_id=DEFAULT_TENANT_ID, company_name="管理组")
    await a_tenant(session, id=2, tenant_id=OTHER_TENANT, company_name="蓝天科技")

    await graph.admin.sync_configs()

    assert graph.configs.calls == [(DEFAULT_TENANT_ID, [OTHER_TENANT])]
