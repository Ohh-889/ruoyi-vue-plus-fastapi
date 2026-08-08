"""租户仓储：筛选、排序、以及生成新编号时要避开哪些。"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageWindow, SortDirection, SortItem
from app.infra.db.mixins import DelFlag
from app.modules.tenant.listing import TenantCriteria
from app.modules.tenant.repository import TenantRepository
from app.shared.enums import Status
from tests.modules.tenant.conftest import make_tenant


@pytest.fixture
async def repository(session: AsyncSession) -> TenantRepository:
    session.add_all(
        [
            make_tenant("000000", id=1, company_name="管理组", status=Status.NORMAL),
            make_tenant("000001", id=2, company_name="蓝天科技", contact_user_name="张三"),
            make_tenant("000002", id=3, company_name="蓝天医疗", status=Status.DISABLED),
            make_tenant("000003", id=4, company_name="已注销", del_flag=DelFlag.DELETED),
        ]
    )
    await session.commit()
    return TenantRepository(session)


async def test_company_name_filter_is_a_partial_match(repository: TenantRepository) -> None:
    result = await repository.page(TenantCriteria(company_name="蓝天"), PageWindow(1, 10))

    assert [row.tenant_id for row in result.records] == ["000001", "000002"]


async def test_soft_deleted_tenants_stay_out_of_the_list(repository: TenantRepository) -> None:
    result = await repository.page(TenantCriteria(), PageWindow(1, 10))

    assert "000003" not in [row.tenant_id for row in result.records]


async def test_list_can_be_sorted_by_a_whitelisted_column(repository: TenantRepository) -> None:
    criteria = TenantCriteria(sort=(SortItem("tenantId", SortDirection.DESC),))

    result = await repository.page(criteria, PageWindow(1, 10))

    assert [row.tenant_id for row in result.records] == ["000002", "000001", "000000"]


async def test_company_name_is_free_when_only_the_row_itself_holds_it(
    repository: TenantRepository,
) -> None:
    """改自己的时候要把自己排除掉，否则改个电话都会被自己的名字挡下来。"""
    taken = await repository.exists_company_name(company_name="蓝天科技", exclude_id=None)
    own = await repository.exists_company_name(company_name="蓝天科技", exclude_id=2)

    assert (taken, own) == (True, False)


async def test_used_tenant_ids_include_the_soft_deleted_ones(
    repository: TenantRepository,
) -> None:
    """编号一辈子不许复用：删掉的租户名下的数据还带着那个编号躺在库里。"""
    used = await repository.all_tenant_ids()

    assert "000003" in used


async def test_sync_targets_skip_disabled_and_deleted_tenants(
    repository: TenantRepository,
) -> None:
    enabled = await repository.enabled_tenant_ids()

    assert enabled == ["000000", "000001"]
