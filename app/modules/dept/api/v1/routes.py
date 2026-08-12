"""部门管理 v1 路由。

路径全是驼峰（`deptTree`、`optionselect`），不是笔误：RuoYi 前端里写死的就是它们，改成别的
写法要两个仓库一起发版。

带固定路径的几条都声明在 `/{dept_id}` 前面。FastAPI 按声明顺序匹配，反过来的话 `list`、
`optionselect` 会被当成部门 id 传进去，然后一律 422。
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Path, Query
from pydantic import StringConstraints

from app.core.operlog import BusinessType, OperLogRoute, oper_log
from app.core.response import R
from app.modules.auth.dependencies import require_perm
from app.modules.dept.api.v1.schemas import (
    DeptQuery,
    DeptResponse,
    DeptSaveRequest,
    DeptTreeResponse,
    DeptUpdateRequest,
)
from app.modules.dept.constants import DeptPerm
from app.modules.dept.dependencies import DeptAdminServiceDep, DeptServiceDep

router = APIRouter(prefix="/system/dept", tags=["system-dept"], route_class=OperLogRoute)

DeptIdPath = Annotated[int, Path(gt=0, description="部门ID")]

# 一串部门 id。可以重复传，也可以在一个参数里用逗号隔开——Spring 的 `Long[]` 两种都收，前端
# 两种写法都出现过。格式不对由 FastAPI 直接回 422，不用等到端点里 int() 抛出来变成 500。
# 正则挂在元素类型上：挂到 Query 上是在约束整个 list，pydantic 会直接抛 TypeError。
DeptId = Annotated[str, StringConstraints(pattern=r"^\d+(,\d+)*$")]
DeptIdsQuery = Annotated[
    list[DeptId] | None,
    Query(alias="deptIds", description="部门ID，可重复传或逗号分隔"),
]


def parse_dept_ids(raw: list[str] | None) -> list[int] | None:
    """把查询参数上的部门 id 拍平成一个列表。没传给 None，表示不限定。"""
    if raw is None:
        return None
    return [int(part) for item in raw for part in item.split(",")]


# 查询接口不标 @oper_log
@router.get(
    "/list",
    response_model=R[list[DeptResponse]],
    dependencies=[require_perm(DeptPerm.LIST)],
    summary="获取部门列表",
)
async def list_depts(
    query: Annotated[DeptQuery, Query()],
    service: DeptServiceDep,
) -> R[list[DeptResponse]]:
    """部门列表，平铺返回，前端按 parentId 组树。"""
    depts = await service.list_depts(query.to_criteria())
    return R.ok([DeptResponse.from_view(view) for view in depts])


# 查询接口不标 @oper_log
@router.get(
    "/list/exclude/{dept_id}",
    response_model=R[list[DeptResponse]],
    dependencies=[require_perm(DeptPerm.LIST)],
    summary="查询部门列表（排除节点）",
)
async def list_depts_excluding(
    dept_id: DeptIdPath,
    service: DeptServiceDep,
) -> R[list[DeptResponse]]:
    """选上级部门的下拉框用它：去掉这个部门和它的子孙，选中它们就成环了。"""
    depts = await service.list_excluding_subtree(dept_id)
    return R.ok([DeptResponse.from_view(view) for view in depts])


# 查询接口不标 @oper_log
@router.get(
    "/deptTree",
    response_model=R[list[DeptTreeResponse]],
    response_model_exclude_none=True,
    # RuoYi 的部门树挂在用户管理那个 Controller 上，卡的是 system:user:list。这条是部门
    # 管理页自己的树，跟着本模块的列表码走。
    dependencies=[require_perm(DeptPerm.LIST)],
    summary="获取部门树列表",
)
async def dept_tree(
    query: Annotated[DeptQuery, Query()],
    service: DeptServiceDep,
) -> R[list[DeptTreeResponse]]:
    """当前租户的部门下拉树。"""
    nodes = await service.tree(query.to_criteria())
    return R.ok([DeptTreeResponse.from_node(node) for node in nodes])


# 查询接口不标 @oper_log
@router.get(
    "/optionselect",
    response_model=R[list[DeptResponse]],
    dependencies=[require_perm(DeptPerm.QUERY)],
    summary="获取部门选择框列表",
)
async def option_select(
    service: DeptServiceDep,
    dept_ids: DeptIdsQuery = None,
) -> R[list[DeptResponse]]:
    """没停用的部门。不传 deptIds 就是全部。"""
    depts = await service.list_enabled(parse_dept_ids(dept_ids))
    return R.ok([DeptResponse.from_view(view) for view in depts])


@router.post(
    "",
    response_model=R[DeptResponse],
    status_code=HTTPStatus.CREATED,
    dependencies=[require_perm(DeptPerm.ADD)],
    summary="新增部门",
)
@oper_log("部门管理", business_type=BusinessType.INSERT)
async def create_dept(body: DeptSaveRequest, service: DeptAdminServiceDep) -> R[DeptResponse]:
    view = await service.create(body.to_draft())
    return R.ok(DeptResponse.from_view(view), msg="新增成功")


@router.put(
    "",
    response_model=R[DeptResponse],
    dependencies=[require_perm(DeptPerm.EDIT)],
    summary="修改部门",
)
@oper_log("部门管理", business_type=BusinessType.UPDATE)
async def update_dept(body: DeptUpdateRequest, service: DeptAdminServiceDep) -> R[DeptResponse]:
    view = await service.update(body.dept_id, body.to_draft())
    return R.ok(DeptResponse.from_view(view), msg="修改成功")


@router.delete(
    "/{dept_id}",
    response_model=R[None],
    dependencies=[require_perm(DeptPerm.REMOVE)],
    summary="删除部门",
)
@oper_log("部门管理", business_type=BusinessType.DELETE)
async def delete_dept(dept_id: DeptIdPath, service: DeptAdminServiceDep) -> R[None]:
    await service.delete(dept_id)
    return R.ok(msg="删除成功")


# 查询接口不标 @oper_log。声明在最后：前面那些固定路径都得先匹配上。
@router.get(
    "/{dept_id}",
    response_model=R[DeptResponse],
    dependencies=[require_perm(DeptPerm.QUERY)],
    summary="获取部门详细信息",
)
async def get_dept(dept_id: DeptIdPath, service: DeptServiceDep) -> R[DeptResponse]:
    return R.ok(DeptResponse.from_view(await service.get_within_scope(dept_id)))
