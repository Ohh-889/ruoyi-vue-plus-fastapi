"""部门的查询和增删改用例。"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import DEFAULT_TENANT_ID
from app.modules.dept.constants import DEFAULT_DEPT_ID
from app.modules.dept.exceptions import (
    DefaultDeptProtected,
    DeptCycle,
    DeptHasChildren,
    DeptHasNormalChildren,
    DeptHasPosts,
    DeptHasUsers,
    DeptNameDuplicated,
    DeptNotFound,
    DeptParentIsSelf,
    ParentDeptDisabled,
)
from app.modules.dept.listing import DeptCriteria
from app.modules.dept.models import Dept
from app.modules.dept.service import DeptAdminService, DeptDraft, DeptService
from app.shared.enums import Status
from tests.modules.dept.conftest import a_post, a_user, make_dept, store


async def a_dept(session: AsyncSession, name: str = "研发部") -> Dept:
    dept = Dept(tenant_id=DEFAULT_TENANT_ID, dept_name=name)
    session.add(dept)
    await session.commit()
    return dept


def a_draft(**overrides: object) -> DeptDraft:
    fields: dict[str, object] = {"dept_name": "研发部", "order_num": 1, "parent_id": 100}
    fields.update(overrides)
    return DeptDraft(**fields)  # type: ignore[arg-type]


async def test_an_existing_dept_gives_its_name(
    service: DeptService, async_session: AsyncSession
) -> None:
    dept = await a_dept(async_session)

    assert await service.name_of(dept.id) == "研发部"


async def test_no_dept_gives_an_empty_string(service: DeptService) -> None:
    """管理员建号时可以不选部门，dept_id 允许为空。"""
    assert await service.name_of(None) == ""


async def test_an_unknown_dept_gives_an_empty_string(service: DeptService) -> None:
    """不抛异常：调它的是登录流程，为一个只用来显示的名字让人登不进来不值当。"""
    assert await service.name_of(999) == ""


async def test_a_soft_deleted_dept_gives_an_empty_string(
    service: DeptService, async_session: AsyncSession
) -> None:
    dept = await a_dept(async_session)
    dept.mark_deleted()
    await async_session.commit()

    assert await service.name_of(dept.id) == ""


async def test_subtree_ids_include_the_department_and_all_descendants(
    service: DeptService, async_session: AsyncSession
) -> None:
    await store(
        async_session,
        make_dept(100, "0", name="总部"),
        make_dept(101, "0,100", parent_id=100, name="研发"),
        make_dept(102, "0,100,101", parent_id=101, name="平台"),
        make_dept(1000, "0", name="别的部门"),
    )

    assert await service.subtree_ids(100) == [100, 101, 102]


async def test_batch_names_skip_deleted_departments(
    service: DeptService, async_session: AsyncSession
) -> None:
    deleted = make_dept(101, "0", name="旧部门")
    await store(async_session, make_dept(100, "0", name="研发"), deleted)
    deleted.mark_deleted()
    await async_session.commit()

    assert await service.names_of({100, 101, 999}) == {100: "研发"}


async def test_department_tree_matches_ruoyi_node_shape_and_order(
    service: DeptService, async_session: AsyncSession
) -> None:
    await store(
        async_session,
        make_dept(100, "0", name="总部", order_num=0),
        make_dept(102, "0,100", parent_id=100, name="销售", order_num=2, status=Status.DISABLED),
        make_dept(101, "0,100", parent_id=100, name="研发", order_num=1),
    )

    roots = await service.tree(DeptCriteria())

    assert [(node.id, node.label, node.disabled) for node in roots] == [(100, "总部", False)]
    assert [(node.id, node.label, node.disabled) for node in roots[0].children] == [
        (101, "研发", False),
        (102, "销售", True),
    ]


async def test_filtered_department_without_its_parent_becomes_a_tree_root(
    service: DeptService, async_session: AsyncSession
) -> None:
    await store(
        async_session,
        make_dept(100, "0", name="总部"),
        make_dept(101, "0,100", parent_id=100, name="平台研发"),
    )

    roots = await service.tree(DeptCriteria(dept_name="平台"))

    assert len(roots) == 1
    assert (roots[0].id, roots[0].parent_id, roots[0].label) == (101, 100, "平台研发")


async def test_belong_department_limits_the_tree_to_its_subtree(
    service: DeptService, async_session: AsyncSession
) -> None:
    await store(
        async_session,
        make_dept(100, "0", name="总部"),
        make_dept(101, "0,100", parent_id=100, name="研发"),
        make_dept(200, "0", name="分部"),
    )

    roots = await service.tree(DeptCriteria(belong_dept_id=100))

    assert [node.id for node in roots] == [100]
    assert [node.id for node in roots[0].children] == [101]


async def test_the_list_stays_flat_and_skips_deleted_rows(
    service: DeptService, async_session: AsyncSession
) -> None:
    deleted = make_dept(102, "0,100", parent_id=100, name="已撤销")
    await store(
        async_session,
        make_dept(100, "0", name="总部"),
        make_dept(101, "0,100", parent_id=100, name="研发"),
        deleted,
    )
    deleted.mark_deleted()
    await async_session.commit()

    depts = await service.list_depts(DeptCriteria())

    assert [(view.id, view.dept_name) for view in depts] == [(100, "总部"), (101, "研发")]


async def test_detail_carries_the_parent_name(
    service: DeptService, async_session: AsyncSession
) -> None:
    await store(
        async_session,
        make_dept(100, "0", name="总部"),
        make_dept(101, "0,100", parent_id=100, name="研发"),
    )

    view = await service.get(101)

    assert (view.dept_name, view.parent_name, view.ancestors) == ("研发", "总部", "0,100")


async def test_a_top_level_department_has_no_parent_name(
    service: DeptService, async_session: AsyncSession
) -> None:
    """根不是一行数据，parent_id 是 0，查不出名字来。"""
    await store(async_session, make_dept(100, "0", name="总部"))

    assert (await service.get(100)).parent_name is None


async def test_the_leader_id_is_resolved_into_a_nickname(
    service: DeptService, async_session: AsyncSession
) -> None:
    await store(async_session, make_dept(100, "0", name="总部", leader=7))
    await a_user(async_session, dept_id=100, user_id=7)

    assert (await service.get(100)).leader_name == "用户7"
    assert [view.leader_name for view in await service.list_depts(DeptCriteria())] == ["用户7"]


async def test_a_department_without_a_leader_has_no_leader_name(
    service: DeptService, async_session: AsyncSession
) -> None:
    await store(async_session, make_dept(100, "0", name="总部"))

    assert (await service.get(100)).leader_name is None


async def test_a_leader_who_no_longer_exists_leaves_the_name_empty(
    service: DeptService, async_session: AsyncSession
) -> None:
    """负责人的账号可能已经删掉了，这时只是没名字，不该让整个部门查不出来。"""
    await store(async_session, make_dept(100, "0", name="总部", leader=999))

    view = await service.get(100)

    assert (view.leader, view.leader_name) == (999, None)


async def test_detail_of_an_unknown_department_is_rejected(service: DeptService) -> None:
    with pytest.raises(DeptNotFound):
        await service.get(999)


async def test_excluding_a_node_drops_it_together_with_its_whole_subtree(
    service: DeptService, async_session: AsyncSession
) -> None:
    """选上级部门的下拉框：自己和自己的下级都不能出现，选中就成环了。"""
    await store(
        async_session,
        make_dept(100, "0", name="总部"),
        make_dept(101, "0,100", parent_id=100, name="研发"),
        make_dept(102, "0,100,101", parent_id=101, name="平台"),
        make_dept(1000, "0", name="另一个顶级部门"),
    )

    depts = await service.list_excluding_subtree(101)

    assert [view.id for view in depts] == [100, 1000]


async def test_the_option_list_leaves_out_disabled_departments(
    service: DeptService, async_session: AsyncSession
) -> None:
    await store(
        async_session,
        make_dept(100, "0", name="总部"),
        make_dept(101, "0,100", parent_id=100, name="已停用", status=Status.DISABLED),
    )

    assert [view.id for view in await service.list_enabled()] == [100]


async def test_the_option_list_can_be_limited_to_a_few_ids(
    service: DeptService, async_session: AsyncSession
) -> None:
    await store(
        async_session,
        make_dept(100, "0", name="总部"),
        make_dept(101, "0,100", parent_id=100, name="研发"),
    )

    assert [view.id for view in await service.list_enabled([101])] == [101]


async def test_a_new_department_gets_its_ancestors_from_the_parent(
    admin: DeptAdminService, async_session: AsyncSession
) -> None:
    await store(async_session, make_dept(100, "0", name="总部"))

    view = await admin.create(a_draft(parent_id=100))

    assert (view.parent_id, view.ancestors) == (100, "0,100")
    assert view.created_at is not None


async def test_the_created_department_comes_back_fully_resolved(
    admin: DeptAdminService, async_session: AsyncSession
) -> None:
    """新增的响应和详情接口给的是同一份东西，前端保存完不用再拉一次。"""
    await store(async_session, make_dept(100, "0", name="总部"))
    await a_user(async_session, dept_id=100, user_id=7)

    view = await admin.create(a_draft(parent_id=100, leader=7))

    assert (view.parent_name, view.leader_name) == ("总部", "用户7")


async def test_a_department_can_be_created_at_the_root(
    admin: DeptAdminService, async_session: AsyncSession
) -> None:
    view = await admin.create(a_draft(parent_id=0, dept_name="总部"))

    assert (view.parent_id, view.ancestors) == (0, "0")


async def test_creating_under_an_unknown_parent_is_rejected(admin: DeptAdminService) -> None:
    with pytest.raises(DeptNotFound):
        await admin.create(a_draft(parent_id=999))


async def test_creating_under_a_disabled_parent_is_rejected(
    admin: DeptAdminService, async_session: AsyncSession
) -> None:
    """停用的部门下面挂新部门，新部门一建出来就是不可用的。"""
    await store(async_session, make_dept(100, "0", name="总部", status=Status.DISABLED))

    with pytest.raises(ParentDeptDisabled):
        await admin.create(a_draft(parent_id=100))


async def test_a_duplicated_name_under_the_same_parent_is_rejected(
    admin: DeptAdminService, async_session: AsyncSession
) -> None:
    await store(
        async_session,
        make_dept(100, "0", name="总部"),
        make_dept(101, "0,100", parent_id=100, name="研发部"),
    )

    with pytest.raises(DeptNameDuplicated):
        await admin.create(a_draft(parent_id=100, dept_name="研发部"))


async def test_the_same_name_under_a_different_parent_is_fine(
    admin: DeptAdminService, async_session: AsyncSession
) -> None:
    await store(
        async_session,
        make_dept(100, "0", name="总部"),
        make_dept(200, "0", name="分部"),
        make_dept(101, "0,100", parent_id=100, name="研发部"),
    )

    view = await admin.create(a_draft(parent_id=200, dept_name="研发部"))

    assert view.parent_id == 200


async def test_a_deleted_department_does_not_block_the_name(
    admin: DeptAdminService, async_session: AsyncSession
) -> None:
    """软删除之后重建同名部门是常见操作，所以表上没有唯一约束，查重也要跳过删掉的行。"""
    gone = make_dept(101, "0,100", parent_id=100, name="研发部")
    await store(async_session, make_dept(100, "0", name="总部"), gone)
    gone.mark_deleted()
    await async_session.commit()

    view = await admin.create(a_draft(parent_id=100, dept_name="研发部"))

    assert view.dept_name == "研发部"


async def test_renaming_a_department_keeps_its_place_in_the_tree(
    admin: DeptAdminService, async_session: AsyncSession
) -> None:
    await store(
        async_session,
        make_dept(100, "0", name="总部"),
        make_dept(101, "0,100", parent_id=100, name="研发"),
    )

    view = await admin.update(101, a_draft(parent_id=100, dept_name="平台研发"))

    assert (view.dept_name, view.parent_id, view.ancestors) == ("平台研发", 100, "0,100")


async def test_moving_a_department_rewrites_the_ancestors_of_its_whole_subtree(
    admin: DeptAdminService, service: DeptService, async_session: AsyncSession
) -> None:
    """只改自己那一行的话，按 ancestors 查子树和按 parent_id 查直接下级会给出两套结果。"""
    await store(
        async_session,
        make_dept(100, "0", name="总部"),
        make_dept(200, "0", name="分部"),
        make_dept(101, "0,100", parent_id=100, name="研发"),
        make_dept(102, "0,100,101", parent_id=101, name="平台"),
        make_dept(103, "0,100,101,102", parent_id=102, name="基础架构"),
    )

    await admin.update(101, a_draft(parent_id=200, dept_name="研发"))

    moved = await service.list_depts(DeptCriteria())
    assert {view.id: view.ancestors for view in moved} == {
        100: "0",
        200: "0",
        101: "0,200",
        102: "0,200,101",
        103: "0,200,101,102",
    }


async def test_a_department_cannot_become_its_own_parent(
    admin: DeptAdminService, async_session: AsyncSession
) -> None:
    await store(
        async_session,
        make_dept(100, "0", name="总部"),
        make_dept(101, "0,100", parent_id=100, name="研发"),
    )

    with pytest.raises(DeptParentIsSelf):
        await admin.update(101, a_draft(parent_id=101, dept_name="研发"))


async def test_a_department_cannot_move_below_its_own_descendant(
    admin: DeptAdminService, async_session: AsyncSession
) -> None:
    await store(
        async_session,
        make_dept(100, "0", name="总部"),
        make_dept(101, "0,100", parent_id=100, name="研发"),
        make_dept(102, "0,100,101", parent_id=101, name="平台"),
    )

    with pytest.raises(DeptCycle):
        await admin.update(101, a_draft(parent_id=102, dept_name="研发"))


async def test_disabling_a_department_with_running_children_is_rejected(
    admin: DeptAdminService, async_session: AsyncSession
) -> None:
    await store(
        async_session,
        make_dept(100, "0", name="总部"),
        make_dept(101, "0,100", parent_id=100, name="研发"),
        make_dept(102, "0,100,101", parent_id=101, name="平台"),
    )

    with pytest.raises(DeptHasNormalChildren):
        await admin.update(101, a_draft(parent_id=100, dept_name="研发", status=Status.DISABLED))


async def test_disabling_a_department_that_still_has_users_is_rejected(
    admin: DeptAdminService, async_session: AsyncSession
) -> None:
    await store(
        async_session,
        make_dept(100, "0", name="总部"),
        make_dept(101, "0,100", parent_id=100, name="研发"),
    )
    await a_user(async_session, dept_id=101)

    with pytest.raises(DeptHasUsers):
        await admin.update(101, a_draft(parent_id=100, dept_name="研发", status=Status.DISABLED))


async def test_enabling_a_department_enables_its_disabled_ancestors(
    admin: DeptAdminService, service: DeptService, async_session: AsyncSession
) -> None:
    """祖先里有停用的话，这个部门启用了也只是挂在一条断掉的链上，前端的树根本展不开。"""
    await store(
        async_session,
        make_dept(100, "0", name="总部", status=Status.DISABLED),
        make_dept(101, "0,100", parent_id=100, name="研发", status=Status.DISABLED),
        make_dept(102, "0,100,101", parent_id=101, name="平台", status=Status.DISABLED),
    )

    await admin.update(102, a_draft(parent_id=101, dept_name="平台", status=Status.NORMAL))

    assert {view.id: view.status for view in await service.list_depts(DeptCriteria())} == {
        100: Status.NORMAL,
        101: Status.NORMAL,
        102: Status.NORMAL,
    }


async def test_deleting_a_department_only_marks_the_row(
    admin: DeptAdminService, service: DeptService, async_session: AsyncSession
) -> None:
    await store(
        async_session,
        make_dept(100, "0", name="总部"),
        make_dept(101, "0,100", parent_id=100, name="研发"),
    )

    await admin.delete(101)

    assert [view.id for view in await service.list_depts(DeptCriteria())] == [100]


async def test_the_default_department_cannot_be_deleted(admin: DeptAdminService) -> None:
    with pytest.raises(DefaultDeptProtected):
        await admin.delete(DEFAULT_DEPT_ID)


async def test_deleting_an_unknown_department_is_rejected(admin: DeptAdminService) -> None:
    with pytest.raises(DeptNotFound):
        await admin.delete(999)


async def test_a_department_with_children_cannot_be_deleted(
    admin: DeptAdminService, async_session: AsyncSession
) -> None:
    await store(
        async_session,
        make_dept(101, "0", name="研发"),
        make_dept(102, "0,101", parent_id=101, name="平台"),
    )

    with pytest.raises(DeptHasChildren):
        await admin.delete(101)


async def test_a_department_with_users_cannot_be_deleted(
    admin: DeptAdminService, async_session: AsyncSession
) -> None:
    await store(async_session, make_dept(101, "0", name="研发"))
    await a_user(async_session, dept_id=101)

    with pytest.raises(DeptHasUsers):
        await admin.delete(101)


async def test_a_department_with_posts_cannot_be_deleted(
    admin: DeptAdminService, async_session: AsyncSession
) -> None:
    """sys_post.dept_id 没有外键，部门删掉之后岗位就指向一个不存在的部门，数据库不会拦。"""
    await store(async_session, make_dept(101, "0", name="研发"))
    await a_post(async_session, dept_id=101)

    with pytest.raises(DeptHasPosts):
        await admin.delete(101)
