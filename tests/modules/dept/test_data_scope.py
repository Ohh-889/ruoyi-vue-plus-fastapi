"""部门这一路的数据权限：列表被过滤，单条被 `ensure_visible` 拦，写完清缓存。

对应 RuoYi `SysDeptMapper` 上的 `@DataPermission` 和 `SysDeptServiceImpl.checkDeptDataScope`
那三个调用点，外加挂靠越权那一条。
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.data_scope import RoleScope, data_scope
from app.modules.dept.cache import cached_subtree_ids
from app.modules.dept.exceptions import DeptDataScopeDenied, DeptNotFound
from app.modules.dept.listing import DeptCriteria
from app.modules.dept.service import DeptAdminService, DeptDraft, DeptService
from tests.infra.redis.conftest import FakePrefixedRedis
from tests.modules.dept.conftest import make_dept, store

# 100 是总部，101 挂在它下面，102 是另一支
VISIBLE = 101
HIDDEN = 102


@pytest.fixture(autouse=True)
async def tree(async_session: AsyncSession) -> None:
    await store(
        async_session,
        make_dept(100, "0", name="总部"),
        make_dept(VISIBLE, "0,100", parent_id=100, name="研发部"),
        make_dept(HIDDEN, "0,100", parent_id=100, name="财务部"),
    )


async def test_the_list_only_shows_the_departments_in_scope(service: DeptService) -> None:
    with data_scope((RoleScope(dept_ids=(VISIBLE,)),)):
        views = await service.list_depts(DeptCriteria())

    assert [view.id for view in views] == [VISIBLE]


async def test_a_department_in_scope_passes(service: DeptService) -> None:
    with data_scope((RoleScope(dept_ids=(VISIBLE,)),)):
        await service.ensure_visible(VISIBLE)


async def test_a_department_out_of_scope_is_rejected(service: DeptService) -> None:
    with data_scope((RoleScope(dept_ids=(VISIBLE,)),)), pytest.raises(DeptDataScopeDenied):
        await service.ensure_visible(HIDDEN)


async def test_no_department_id_is_nothing_to_check(service: DeptService) -> None:
    """RuoYi 的 checkDeptDataScope 收到 null 也是直接 return。"""
    with data_scope((RoleScope(dept_ids=()),)):
        await service.ensure_visible(None)


async def test_the_detail_of_an_unknown_department_is_still_a_404(service: DeptService) -> None:
    """先查存在性再校验范围，否则打错一个 id 会报成没权限。"""
    with data_scope((RoleScope(dept_ids=(VISIBLE,)),)), pytest.raises(DeptNotFound):
        await service.get_within_scope(999)


async def test_editing_a_department_out_of_scope_is_rejected(admin: DeptAdminService) -> None:
    with data_scope((RoleScope(dept_ids=(VISIBLE,)),)), pytest.raises(DeptDataScopeDenied):
        await admin.update(HIDDEN, DeptDraft(dept_name="改名", order_num=1, parent_id=100))


async def test_deleting_a_department_out_of_scope_is_rejected(admin: DeptAdminService) -> None:
    with data_scope((RoleScope(dept_ids=(VISIBLE,)),)), pytest.raises(DeptDataScopeDenied):
        await admin.delete(HIDDEN)


async def test_a_department_cannot_be_moved_under_an_invisible_parent(
    admin: DeptAdminService,
) -> None:
    """挂靠越权：权限码只说"能改部门"，改到一个自己看不见的上级下面等于凭空开一条路。"""
    with data_scope((RoleScope(dept_ids=(VISIBLE,)),)), pytest.raises(DeptDataScopeDenied):
        await admin.update(VISIBLE, DeptDraft(dept_name="研发部", order_num=1, parent_id=HIDDEN))


async def test_a_department_cannot_be_created_under_an_invisible_parent(
    admin: DeptAdminService,
) -> None:
    with data_scope((RoleScope(dept_ids=(VISIBLE,)),)), pytest.raises(DeptDataScopeDenied):
        await admin.create(DeptDraft(dept_name="新部门", order_num=1, parent_id=HIDDEN))


async def test_changing_the_tree_drops_the_subtree_cache(
    admin: DeptAdminService, service: DeptService, redis: FakePrefixedRedis
) -> None:
    """缓存的是"某个部门管着哪些部门"，树一动那份答案就作废了。

    不清的话新建的部门在数据权限上不属于任何人的范围，最长 30 天看不见。
    """
    before = await cached_subtree_ids(redis, service, 100)

    view = await admin.create(DeptDraft(dept_name="新部门", order_num=1, parent_id=100))

    assert view.id not in before
    assert view.id in await cached_subtree_ids(redis, service, 100)
