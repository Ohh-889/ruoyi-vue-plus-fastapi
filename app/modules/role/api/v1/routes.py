"""角色管理 v1 路由。

路径沿用 RuoYi 的驼峰写法（`optionselect`、`changeStatus`、`authUser/...`），改成别的写法要
两个仓库一起发版。

带固定路径的几条都声明在 `/{role_id}` 前面。FastAPI 按声明顺序匹配，反过来的话 `list`、
`optionselect` 会被当成角色 id 传进去，然后一律 422。

导出回的是 xlsx 文件流，本模块只有这一条不走 `R` 信封，理由写在 `export_roles` 上。
"""

from __future__ import annotations

from collections.abc import Sequence
from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Path, Query
from starlette.responses import Response

from app.core.excel import XLSX_MEDIA_TYPE, open_workbook, xlsx_response
from app.core.operlog import BusinessType, OperLogRoute, oper_log
from app.core.pagination import Page
from app.core.response import R
from app.core.translation import TransType, provide_translations
from app.modules.auth.dependencies import CurrentUserDep, require_perm
from app.modules.oss.dependencies import OssServiceDep
from app.modules.oss.service import OssService
from app.modules.role.api.deps import (
    RoleAdminServiceDep,
    RoleLabelsDep,
    RoleServiceDep,
)
from app.modules.role.api.v1.schemas import (
    AuthUserBatchQuery,
    AuthUserCancelRequest,
    AuthUserQuery,
    AuthUserResponse,
    RoleDataScopeRequest,
    RoleDeptTreeResponse,
    RoleExportRow,
    RoleFilterQuery,
    RoleListQuery,
    RoleOptionQuery,
    RoleResponse,
    RoleSaveRequest,
    RoleStatusRequest,
    RoleUpdateRequest,
)
from app.modules.role.constants import RolePerm
from app.modules.user.dependencies import UserServiceDep
from app.modules.user.listing import UserListItem

router = APIRouter(prefix="/system/role", tags=["system-role"], route_class=OperLogRoute)

# 逗号分隔的一串角色 id。格式不对由 FastAPI 直接回 422，不用等到端点里 int() 抛出来变成 500。
RoleIdsPath = Annotated[str, Path(pattern=r"^\d+(,\d+)*$", description="逗号分隔的角色ID")]

RoleIdPath = Annotated[int, Path(gt=0, description="角色ID")]


def parse_role_ids(raw: str) -> list[int]:
    """把路径上的 `1,2,3` 解析成 id 列表。格式由上面那个正则先卡过一道。"""
    return [int(part) for part in raw.split(",")]


async def provide_avatar_urls(oss: OssService, items: Sequence[UserListItem]) -> None:
    """备好这一页人的头像地址，`AuthUserResponse.avatar` 上的翻译声明要用。

    穿梭框那两条走的是 `UserService.list_users`，不经过 user 模块那个加载器，所以这里自己
    备一次。一个头像都没有也要备一张空表，理由见 `core/translation.py`。
    """
    avatar_ids = {item.avatar for item in items if item.avatar is not None}
    provide_translations(TransType.OSS_ID_TO_URL, await oss.urls_of(avatar_ids))


# 查询接口不标 @oper_log
@router.get(
    "/list",
    response_model=R[Page[RoleResponse]],
    dependencies=[require_perm(RolePerm.LIST)],
    summary="获取角色列表",
)
async def list_roles(
    query: Annotated[RoleListQuery, Query()],
    service: RoleServiceDep,
) -> R[Page[RoleResponse]]:
    """查询当前租户的角色。"""
    result = await service.list_roles(query.to_criteria(), query.to_window())
    return R.ok(Page.from_result(result.map(RoleResponse.from_view), query=query))


# 查询接口不标 @oper_log
@router.get(
    "/optionselect",
    response_model=R[list[RoleResponse]],
    dependencies=[require_perm(RolePerm.QUERY)],
    summary="获取角色选择框列表",
)
async def option_select(
    query: Annotated[RoleOptionQuery, Query()],
    service: RoleServiceDep,
) -> R[list[RoleResponse]]:
    """角色下拉框。只回没停用的，不传 roleIds 就是全部。"""
    roles = await service.options(query.to_role_ids())
    return R.ok([RoleResponse.from_view(view) for view in roles])


# 查询接口不标 @oper_log
@router.get(
    "/authUser/allocatedList",
    response_model=R[Page[AuthUserResponse]],
    dependencies=[require_perm(RolePerm.LIST)],
    summary="查询已分配用户角色列表",
)
async def allocated_list(
    query: Annotated[AuthUserQuery, Query()],
    users: UserServiceDep,
    oss: OssServiceDep,
) -> R[Page[AuthUserResponse]]:
    """挂着这个角色的人。`sys_user_role` 在 user 模块，列表由它的用例查。"""
    result = await users.list_users(query.to_allocated_filter(), query.to_window())
    await provide_avatar_urls(oss, result.records)
    return R.ok(Page.from_result(result.map(AuthUserResponse.from_item), query=query))


# 查询接口不标 @oper_log
@router.get(
    "/authUser/unallocatedList",
    response_model=R[Page[AuthUserResponse]],
    dependencies=[require_perm(RolePerm.LIST)],
    summary="查询未分配用户角色列表",
)
async def unallocated_list(
    query: Annotated[AuthUserQuery, Query()],
    users: UserServiceDep,
    oss: OssServiceDep,
) -> R[Page[AuthUserResponse]]:
    """还没挂这个角色的人，给授权穿梭框用。"""
    result = await users.list_users(query.to_unallocated_filter(), query.to_window())
    await provide_avatar_urls(oss, result.records)
    return R.ok(Page.from_result(result.map(AuthUserResponse.from_item), query=query))


@router.put(
    "/authUser/cancel",
    response_model=R[None],
    dependencies=[require_perm(RolePerm.EDIT)],
    summary="取消授权用户",
)
@oper_log("角色管理", business_type=BusinessType.GRANT)
async def cancel_auth_user(
    body: AuthUserCancelRequest, session: CurrentUserDep, service: RoleAdminServiceDep
) -> R[None]:
    await service.unassign_users(body.role_id, [body.user_id], operator_id=session.user_id)
    return R.ok(msg="取消授权成功")


@router.put(
    "/authUser/cancelAll",
    response_model=R[None],
    dependencies=[require_perm(RolePerm.EDIT)],
    summary="批量取消授权用户",
)
@oper_log("角色管理", business_type=BusinessType.GRANT)
async def cancel_auth_users(
    query: Annotated[AuthUserBatchQuery, Query()],
    session: CurrentUserDep,
    service: RoleAdminServiceDep,
) -> R[None]:
    await service.unassign_users(query.role_id, query.to_user_ids(), operator_id=session.user_id)
    return R.ok(msg="取消授权成功")


@router.put(
    "/authUser/selectAll",
    response_model=R[None],
    dependencies=[require_perm(RolePerm.EDIT)],
    summary="批量选择用户授权",
)
@oper_log("角色管理", business_type=BusinessType.GRANT)
async def select_auth_users(
    query: Annotated[AuthUserBatchQuery, Query()],
    session: CurrentUserDep,
    service: RoleAdminServiceDep,
) -> R[None]:
    await service.assign_users(query.role_id, query.to_user_ids(), operator_id=session.user_id)
    return R.ok(msg="授权成功")


# 查询接口不标 @oper_log
@router.get(
    "/deptTree/{role_id}",
    response_model=R[RoleDeptTreeResponse],
    response_model_exclude_none=True,
    dependencies=[require_perm(RolePerm.LIST)],
    summary="获取对应角色部门树列表",
)
async def role_dept_tree(role_id: RoleIdPath, service: RoleServiceDep) -> R[RoleDeptTreeResponse]:
    """分配数据权限的界面要的两样：整棵部门树 + 这个角色已经勾中的部门。"""
    return R.ok(RoleDeptTreeResponse.from_tree(await service.dept_tree(role_id)))


@router.put(
    "/dataScope",
    response_model=R[RoleResponse],
    dependencies=[require_perm(RolePerm.EDIT)],
    summary="修改保存数据权限",
)
@oper_log("角色管理", business_type=BusinessType.UPDATE)
async def update_data_scope(
    body: RoleDataScopeRequest, service: RoleAdminServiceDep
) -> R[RoleResponse]:
    view = await service.set_data_scope(body.role_id, body.to_draft())
    return R.ok(RoleResponse.from_view(view), msg="修改成功")


@router.put(
    "/changeStatus",
    response_model=R[RoleResponse],
    dependencies=[require_perm(RolePerm.EDIT)],
    summary="角色状态修改",
)
@oper_log("角色管理", business_type=BusinessType.UPDATE)
async def change_status(body: RoleStatusRequest, service: RoleAdminServiceDep) -> R[RoleResponse]:
    view = await service.change_status(body.role_id, body.status)
    return R.ok(RoleResponse.from_view(view), msg="修改成功")


@router.post(
    "",
    response_model=R[RoleResponse],
    status_code=HTTPStatus.CREATED,
    dependencies=[require_perm(RolePerm.ADD)],
    summary="新增角色",
)
@oper_log("角色管理", business_type=BusinessType.INSERT)
async def create_role(body: RoleSaveRequest, service: RoleAdminServiceDep) -> R[RoleResponse]:
    view = await service.create(body.to_draft())
    return R.ok(RoleResponse.from_view(view), msg="新增成功")


@router.put(
    "",
    response_model=R[RoleResponse],
    dependencies=[require_perm(RolePerm.EDIT)],
    summary="修改保存角色",
)
@oper_log("角色管理", business_type=BusinessType.UPDATE)
async def update_role(body: RoleUpdateRequest, service: RoleAdminServiceDep) -> R[RoleResponse]:
    view = await service.update(body.role_id, body.to_draft())
    return R.ok(RoleResponse.from_view(view), msg="修改成功")


@router.delete(
    "/{role_ids}",
    response_model=R[None],
    dependencies=[require_perm(RolePerm.REMOVE)],
    summary="删除角色",
)
@oper_log("角色管理", business_type=BusinessType.DELETE)
async def delete_roles(role_ids: RoleIdsPath, service: RoleAdminServiceDep) -> R[None]:
    """删一批角色。有人挂着的角色不让删，一条过不了整批都不删。"""
    await service.delete(parse_role_ids(role_ids))
    return R.ok(msg="删除成功")


@router.post(
    "/export",
    response_model=None,
    responses={HTTPStatus.OK: {"content": {XLSX_MEDIA_TYPE: {}}, "description": "xlsx 文件"}},
    dependencies=[require_perm(RolePerm.EXPORT)],
    summary="导出角色列表",
)
@oper_log("角色管理", business_type=BusinessType.EXPORT)
async def export_roles(
    query: Annotated[RoleFilterQuery, Query()],
    service: RoleServiceDep,
    labels: RoleLabelsDep,
) -> Response:
    """按列表页的筛选条件导出，筛选和排序和 `/list` 是同一套，但不收分页参数。

    导出的是条件命中的全部数据，收下 current/size 只会让 Swagger 上多出两个填了不生效的
    参数，让人以为能按页导。要"只导这几行"得靠一批显式的 id，不能靠列表页翻到第几页。

    这是本模块唯一不走 `R` 信封的接口：xlsx 是二进制文件，没有信封可包。所以显式写了
    `response_model=None` 并在 `responses` 里声明 content type，Swagger 上画的和真实返回
    仍然是同一件事。

    一页一页取、一页一页写，整张表不进内存。文件落在磁盘上，发完由响应的后台任务删掉。
    """
    async with open_workbook(RoleExportRow, sheet_name="角色数据") as writer:
        async for page in service.iter_export_pages(query.to_criteria()):
            await writer.add([RoleExportRow.from_view(view, labels) for view in page])
    return xlsx_response(writer.path, "角色数据.xlsx")


# 查询接口不标 @oper_log。声明在最后：前面那些固定路径都得先匹配上。
@router.get(
    "/{role_id}",
    response_model=R[RoleResponse],
    dependencies=[require_perm(RolePerm.QUERY)],
    summary="获取角色详细信息",
)
async def get_role(role_id: RoleIdPath, service: RoleServiceDep) -> R[RoleResponse]:
    return R.ok(RoleResponse.from_view(await service.get(role_id)))
