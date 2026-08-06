"""岗位管理 v1 路由。

路径沿用 RuoYi 的驼峰写法（`optionselect`、`deptTree`），改成别的写法要两个仓库一起发版。

带固定路径的几条都声明在 `/{post_id}` 前面。FastAPI 按声明顺序匹配，反过来的话 `list`、
`optionselect` 会被当成岗位 id 传进去，然后一律 422。
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.core.operlog import BusinessType, OperLogRoute, oper_log
from app.core.pagination import Page
from app.core.response import R
from app.modules.auth.api.deps import SuperAdminDep
from app.modules.dept.dependencies import DeptServiceDep
from app.modules.post.api.deps import PostServiceDep
from app.modules.post.api.v1.schemas import (
    DeptTreeQuery,
    DeptTreeResponse,
    PostListQuery,
    PostOptionQuery,
    PostResponse,
    PostSaveRequest,
    PostUpdateRequest,
)

router = APIRouter(prefix="/system/post", tags=["system-post"], route_class=OperLogRoute)

# 逗号分隔的一串岗位 id。格式不对由 FastAPI 直接回 422，不用等到端点里 int() 抛出来变成 500。
PostIdsPath = Annotated[str, Path(pattern=r"^\d+(,\d+)*$", description="逗号分隔的岗位ID")]


def parse_post_ids(raw: str) -> list[int]:
    """把路径上的 `1,2,3` 解析成 id 列表。格式由上面那个正则先卡过一道。"""
    return [int(part) for part in raw.split(",")]


# 查询接口不标 @oper_log
@router.get("/list", response_model=R[Page[PostResponse]], summary="获取岗位列表")
async def list_posts(
    query: Annotated[PostListQuery, Query()],
    _admin: SuperAdminDep,
    service: PostServiceDep,
) -> R[Page[PostResponse]]:
    """查询当前租户的岗位；权限点模块接入前由超级管理员门禁代管。"""
    result = await service.list_posts(query.to_criteria(), query.to_window())
    return R.ok(Page.from_result(result.map(PostResponse.from_view), query=query))


# 查询接口不标 @oper_log
@router.get("/optionselect", response_model=R[list[PostResponse]], summary="获取岗位选择框列表")
async def option_select(
    query: Annotated[PostOptionQuery, Query()],
    _admin: SuperAdminDep,
    service: PostServiceDep,
) -> R[list[PostResponse]]:
    """岗位下拉框。给部门就取那个部门的岗位，给 id 就按 id 取，两个都没给是空列表。"""
    posts = await service.options(dept_id=query.dept_id, post_ids=query.to_post_ids())
    return R.ok([PostResponse.from_view(view) for view in posts])


# 查询接口不标 @oper_log
@router.get(
    "/deptTree",
    response_model=R[list[DeptTreeResponse]],
    response_model_exclude_none=True,
    summary="获取部门树列表",
)
async def dept_tree(
    query: Annotated[DeptTreeQuery, Query()],
    _admin: SuperAdminDep,
    depts: DeptServiceDep,
) -> R[list[DeptTreeResponse]]:
    """岗位归属部门的下拉树。树本身由部门模块的用例算，这里只是岗位管理页要的那个入口。"""
    nodes = await depts.tree(query.to_criteria())
    return R.ok([DeptTreeResponse.from_node(node) for node in nodes])


@router.post("", response_model=R[PostResponse], status_code=HTTPStatus.CREATED, summary="新增岗位")
@oper_log("岗位管理", business_type=BusinessType.INSERT)
async def create_post(
    body: PostSaveRequest, _admin: SuperAdminDep, service: PostServiceDep
) -> R[PostResponse]:
    view = await service.create(body.to_draft())
    return R.ok(PostResponse.from_view(view), msg="新增成功")


@router.put("", response_model=R[PostResponse], summary="修改岗位")
@oper_log("岗位管理", business_type=BusinessType.UPDATE)
async def update_post(
    body: PostUpdateRequest, _admin: SuperAdminDep, service: PostServiceDep
) -> R[PostResponse]:
    view = await service.update(body.post_id, body.to_draft())
    return R.ok(PostResponse.from_view(view), msg="修改成功")


@router.delete("/{post_ids}", response_model=R[None], summary="删除岗位")
@oper_log("岗位管理", business_type=BusinessType.DELETE)
async def delete_posts(
    post_ids: PostIdsPath, _admin: SuperAdminDep, service: PostServiceDep
) -> R[None]:
    """删一批岗位。有人挂着的岗位不让删，一条过不了整批都不删。"""
    await service.delete(parse_post_ids(post_ids))
    return R.ok(msg="删除成功")


# 查询接口不标 @oper_log。声明在最后：前面那些固定路径都得先匹配上。
@router.get("/{post_id}", response_model=R[PostResponse], summary="获取岗位详细信息")
async def get_post(
    post_id: Annotated[int, Path(gt=0, description="岗位ID")],
    _admin: SuperAdminDep,
    service: PostServiceDep,
) -> R[PostResponse]:
    return R.ok(PostResponse.from_view(await service.get(post_id)))
