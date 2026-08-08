"""部门模块给租户开通用的窄入口。

根部门那两列（`parent_id` / `ancestors`）只能一起对，填漏一个的话按 ancestors 查子树和按
parent_id 查直接下级会给出两套互相矛盾的结果，而且两边都不报错。
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import tenant_scope
from app.infra.db.scoping import install_tenant_scoping, uninstall_orm_scoping
from app.modules.dept.constants import ROOT_DEPT_ANCESTORS, ROOT_DEPT_ID
from app.modules.dept.exceptions import DeptNotFound
from app.modules.dept.models import Dept
from app.modules.dept.provisioning import DeptProvisioning
from app.modules.dept.repository import DeptRepository

OTHER_TENANT = "000042"


@pytest.fixture
def scoping() -> Iterator[None]:
    install_tenant_scoping()

    yield

    # 监听器挂在 Session 类上是全进程生效的，不卸干净别的用例也开始被补条件
    uninstall_orm_scoping()


@pytest.fixture
def provisioning(async_session: AsyncSession) -> DeptProvisioning:
    return DeptProvisioning(async_session, DeptRepository(async_session))


async def test_the_root_dept_lands_in_the_tenant_being_provisioned(
    async_session: AsyncSession, provisioning: DeptProvisioning, scoping: None
) -> None:
    with tenant_scope(OTHER_TENANT):
        dept_id = await provisioning.create_root_dept("蓝天科技")
    await async_session.commit()

    dept = await async_session.get_one(Dept, dept_id)
    assert (dept.tenant_id, dept.dept_name) == (OTHER_TENANT, "蓝天科技")


async def test_the_root_dept_hangs_off_the_top(
    async_session: AsyncSession, provisioning: DeptProvisioning, scoping: None
) -> None:
    with tenant_scope(OTHER_TENANT):
        dept_id = await provisioning.create_root_dept("蓝天科技")
    await async_session.commit()

    dept = await async_session.get_one(Dept, dept_id)
    assert (dept.parent_id, dept.ancestors) == (ROOT_DEPT_ID, ROOT_DEPT_ANCESTORS)


async def test_the_leader_is_set_after_the_admin_exists(
    async_session: AsyncSession, provisioning: DeptProvisioning, scoping: None
) -> None:
    """建部门时还没有人，负责人只能等账号建完再回过头来补。"""
    with tenant_scope(OTHER_TENANT):
        dept_id = await provisioning.create_root_dept("蓝天科技")
        await provisioning.set_leader(dept_id, 300)
    await async_session.commit()

    assert (await async_session.get_one(Dept, dept_id)).leader == 300


async def test_setting_the_leader_of_a_missing_dept_is_a_not_found(
    provisioning: DeptProvisioning, scoping: None
) -> None:
    with pytest.raises(DeptNotFound), tenant_scope(OTHER_TENANT):
        await provisioning.set_leader(999, 300)
