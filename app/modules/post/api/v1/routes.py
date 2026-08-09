"""岗位管理 v1 路由。

路径沿用 RuoYi 的驼峰写法（`optionselect`、`deptTree`），改成别的写法要两个仓库一起发版。

带固定路径的几条都声明在 `/{post_id}` 前面。FastAPI 按声明顺序匹配，反过来的话 `list`、
`optionselect` 会被当成岗位 id 传进去，然后一律 422。

导出回的是 xlsx 文件流，本模块只有这一条不走 `R` 信封，理由写在 `export_posts` 上。
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Path, Query
from starlette.responses import Response

from app.core.excel import XLSX_MEDIA_TYPE, open_workbook, xlsx_response
from app.core.operlog import BusinessType, OperLogRoute, oper_log
from app.core.pagination import Page
from app.core.response import R
from app.modules.auth.dependencies import require_perm
from app.modules.dept.dependencies import DeptServiceDep
from app.modules.post.api.deps import PostLabelsDep, PostServiceDep
from app.modules.post.api.v1.schemas import (
    DeptTreeQuery,
    DeptTreeResponse,
    PostExportRow,
    PostFilterQuery,
    PostListQuery,
    PostOptionQuery,
    PostResponse,
    PostSaveRequest,
    PostUpdateRequest,
)
from app.modules.post.constants import PostPerm

router = APIRouter(prefix="/system/post", tags=["system-post"], route_class=OperLogRoute)

# 逗号分隔的一串岗位 id。格式不对由 FastAPI 直接回 422，不用等到端点里 int() 抛出来变成 500。
PostIdsPath = Annotated[str, Path(pattern=r"^\d+(,\d+)*$", description="逗号分隔的岗位ID")]


def parse_post_ids(raw: str) -> list[int]:
    """把路径上的 `1,2,3` 解析成 id 列表。格式由上面那个正则先卡过一道。"""
    return [int(part) for part in raw.split(",")]


# 查询接口不标 @oper_log
@router.get(
    "/list",
    response_model=R[Page[PostResponse]],
    dependencies=[require_perm(PostPerm.LIST)],
    summary="获取岗位列表",
)
async def list_posts(
    query: Annotated[PostListQuery, Query()],
    service: PostServiceDep,
) -> R[Page[PostResponse]]:
    """查询当前租户的岗位。"""
    result = await service.list_posts(query.to_criteria(), query.to_window())
    return R.ok(Page.from_result(result.map(PostResponse.from_view), query=query))


# 查询接口不标 @oper_log
@router.get(
    "/optionselect",
    response_model=R[list[PostResponse]],
    dependencies=[require_perm(PostPerm.QUERY)],
    summary="获取岗位选择框列表",
)
async def option_select(
    query: Annotated[PostOptionQuery, Query()],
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
    dependencies=[require_perm(PostPerm.LIST)],
    summary="获取部门树列表",
)
async def dept_tree(
    query: Annotated[DeptTreeQuery, Query()],
    depts: DeptServiceDep,
) -> R[list[DeptTreeResponse]]:
    """岗位归属部门的下拉树。树本身由部门模块的用例算，这里只是岗位管理页要的那个入口。"""
    nodes = await depts.tree(query.to_criteria())
    return R.ok([DeptTreeResponse.from_node(node) for node in nodes])


@router.post(
    "",
    response_model=R[PostResponse],
    status_code=HTTPStatus.CREATED,
    dependencies=[require_perm(PostPerm.ADD)],
    summary="新增岗位",
)
@oper_log("岗位管理", business_type=BusinessType.INSERT)
async def create_post(body: PostSaveRequest, service: PostServiceDep) -> R[PostResponse]:
    view = await service.create(body.to_draft())
    return R.ok(PostResponse.from_view(view), msg="新增成功")


@router.put(
    "",
    response_model=R[PostResponse],
    dependencies=[require_perm(PostPerm.EDIT)],
    summary="修改岗位",
)
@oper_log("岗位管理", business_type=BusinessType.UPDATE)
async def update_post(body: PostUpdateRequest, service: PostServiceDep) -> R[PostResponse]:
    view = await service.update(body.post_id, body.to_draft())
    return R.ok(PostResponse.from_view(view), msg="修改成功")


@router.delete(
    "/{post_ids}",
    response_model=R[None],
    dependencies=[require_perm(PostPerm.REMOVE)],
    summary="删除岗位",
)
@oper_log("岗位管理", business_type=BusinessType.DELETE)
async def delete_posts(post_ids: PostIdsPath, service: PostServiceDep) -> R[None]:
    """删一批岗位。有人挂着的岗位不让删，一条过不了整批都不删。"""
    await service.delete(parse_post_ids(post_ids))
    return R.ok(msg="删除成功")


@router.post(
    "/export",
    response_model=None,
    responses={HTTPStatus.OK: {"content": {XLSX_MEDIA_TYPE: {}}, "description": "xlsx 文件"}},
    dependencies=[require_perm(PostPerm.EXPORT)],
    summary="导出岗位列表",
)
@oper_log("岗位管理", business_type=BusinessType.EXPORT)
async def export_posts(
    query: Annotated[PostFilterQuery, Query()],
    service: PostServiceDep,
    labels: PostLabelsDep,
) -> Response:
    """按列表页的筛选条件导出，筛选和排序和 `/list` 是同一套，但不收分页参数。

    导出的是条件命中的全部数据，收下 current/size 只会让 Swagger 上多出两个填了不生效的
    参数，让人以为能按页导。要"只导这几行"得靠一批显式的 id，不能靠列表页翻到第几页。

    这是本模块唯一不走 `R` 信封的接口：xlsx 是二进制文件，没有信封可包。所以显式写了
    `response_model=None` 并在 `responses` 里声明 content type，Swagger 上画的和真实返回
    仍然是同一件事。

    一页一页取、一页一页写，整张表不进内存。文件落在磁盘上，发完由响应的后台任务删掉。
    """
    async with open_workbook(PostExportRow, sheet_name="岗位数据") as writer:
        async for page in service.iter_export_pages(query.to_criteria()):
            await writer.add([PostExportRow.from_view(view, labels) for view in page])
    return xlsx_response(writer.path, "岗位数据.xlsx")


# 查询接口不标 @oper_log。声明在最后：前面那些固定路径都得先匹配上。
@router.get(
    "/{post_id}",
    response_model=R[PostResponse],
    dependencies=[require_perm(PostPerm.QUERY)],
    summary="获取岗位详细信息",
)
async def get_post(
    post_id: Annotated[int, Path(gt=0, description="岗位ID")],
    service: PostServiceDep,
) -> R[PostResponse]:
    return R.ok(PostResponse.from_view(await service.get(post_id)))
