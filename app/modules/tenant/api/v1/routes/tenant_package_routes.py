"""租户套餐那一半路由，前缀 `/system/tenant/package`。租户本身在 `tenant_routes.py`。

和租户那一半一样，**只在 `TENANT_ENABLED` 打开时挂载**：关着的时候这几条路径根本不存在。

路径沿用 RuoYi 的驼峰写法（`selectList`、`changeStatus`），改成别的写法要两个仓库一起发版。

带固定路径的几条都声明在 `/{package_id}` 前面。FastAPI 按声明顺序匹配，反过来的话 `list`、
`selectList` 会被当成套餐 id 传进去，然后一律 422。

守卫比 RuoYi 少不了一层：超管门禁加权限点两个都挂，对应它那边
`@SaCheckRole(SUPER_ADMIN)` + `@SaCheckPermission` 两个注解一起用。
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
from app.modules.auth.dependencies import SuperAdminDep, require_perm
from app.modules.tenant.api.deps import TenantLabelsDep, TenantPackageServiceDep
from app.modules.tenant.api.v1.schemas import (
    TenantPackageExportRow,
    TenantPackageFilterQuery,
    TenantPackageListQuery,
    TenantPackageOptionResponse,
    TenantPackageResponse,
    TenantPackageSaveRequest,
    TenantPackageStatusRequest,
    TenantPackageUpdateRequest,
)
from app.modules.tenant.constants import MAX_DELETE_IDS, TenantPackagePerm

LOG_TITLE = "租户套餐"

router = APIRouter(
    prefix="/system/tenant/package", tags=["system-tenant-package"], route_class=OperLogRoute
)

# 逗号分隔的一串主键。格式和条数都卡在这里，由 FastAPI 直接回 422：格式不对的话端点里的
# int() 会抛出来变成 500，条数超了则是一个能让数据库卡住的 IN。超了就拒，不静默截断——截断
# 之后接口回的是"删除成功"，而勾中的套餐还有一半在列表里。
PackageIdsPath = Annotated[
    str,
    Path(
        pattern=rf"^\d+(,\d+){{0,{MAX_DELETE_IDS - 1}}}$",
        description=f"逗号分隔的租户套餐id，最多 {MAX_DELETE_IDS} 个",
    ),
]

PackageIdPath = Annotated[int, Path(gt=0, description="租户套餐id")]


def parse_package_ids(raw: str) -> list[int]:
    """把路径上的 `1,2,3` 解析成 id 列表。格式和条数由上面那个正则先卡过一道。"""
    return [int(part) for part in raw.split(",")]


# 查询接口不标 @oper_log
@router.get(
    "/list",
    response_model=R[Page[TenantPackageResponse]],
    dependencies=[require_perm(TenantPackagePerm.LIST)],
    summary="查询租户套餐列表",
)
async def list_packages(
    query: Annotated[TenantPackageListQuery, Query()],
    _admin: SuperAdminDep,
    service: TenantPackageServiceDep,
) -> R[Page[TenantPackageResponse]]:
    """分页查套餐。

    `sys_tenant_package` 不带隔离列，所以这条接口**不受动态租户影响**：超管切到别家租户之后，
    这里看到的仍然是全部套餐。
    """
    result = await service.list_packages(query.to_criteria(), query.to_window())
    return R.ok(Page.from_result(result.map(TenantPackageResponse.from_view), query=query))


# 查询接口不标 @oper_log
@router.get(
    "/selectList",
    response_model=R[list[TenantPackageOptionResponse]],
    dependencies=[require_perm(TenantPackagePerm.LIST)],
    summary="查询租户套餐下拉选列表",
)
async def select_list(
    _admin: SuperAdminDep, service: TenantPackageServiceDep
) -> R[list[TenantPackageOptionResponse]]:
    """新增租户时那个套餐下拉框，只给状态正常的。"""
    options = await service.options()
    return R.ok([TenantPackageOptionResponse.from_option(option) for option in options])


@router.post(
    "/export",
    response_model=None,
    responses={HTTPStatus.OK: {"content": {XLSX_MEDIA_TYPE: {}}, "description": "xlsx 文件"}},
    dependencies=[require_perm(TenantPackagePerm.EXPORT)],
    summary="导出租户套餐列表",
)
@oper_log(LOG_TITLE, business_type=BusinessType.EXPORT)
async def export_packages(
    query: Annotated[TenantPackageFilterQuery, Query()],
    _admin: SuperAdminDep,
    service: TenantPackageServiceDep,
    labels: TenantLabelsDep,
) -> Response:
    """按列表页的筛选条件导出，筛选和排序和 `/list` 是同一套，但不收分页参数。

    导出的是条件命中的全部数据，收下 current/size 只会让 Swagger 上多出两个填了不生效的
    参数，让人以为能按页导。

    这条和租户导出一样不走 `R` 信封：xlsx 是二进制文件，没有信封可包。所以显式写了
    `response_model=None` 并在 `responses` 里声明 content type，Swagger 上画的和真实返回
    仍然是同一件事。

    一页一页取、一页一页写，整张表不进内存。文件落在磁盘上，发完由响应的后台任务删掉。
    """
    async with open_workbook(TenantPackageExportRow, sheet_name=LOG_TITLE) as writer:
        async for page in service.iter_export_pages(query.to_criteria()):
            await writer.add([TenantPackageExportRow.from_view(view, labels) for view in page])
    return xlsx_response(writer.path, f"{LOG_TITLE}.xlsx")


@router.post(
    "",
    response_model=R[TenantPackageResponse],
    status_code=HTTPStatus.CREATED,
    dependencies=[require_perm(TenantPackagePerm.ADD)],
    summary="新增租户套餐",
)
@oper_log(LOG_TITLE, business_type=BusinessType.INSERT)
async def create_package(
    body: TenantPackageSaveRequest, _admin: SuperAdminDep, service: TenantPackageServiceDep
) -> R[TenantPackageResponse]:
    view = await service.create(body.to_draft())
    return R.ok(TenantPackageResponse.from_view(view), msg="新增成功")


@router.put(
    "",
    response_model=R[TenantPackageResponse],
    dependencies=[require_perm(TenantPackagePerm.EDIT)],
    summary="修改租户套餐",
)
@oper_log(LOG_TITLE, business_type=BusinessType.UPDATE)
async def update_package(
    body: TenantPackageUpdateRequest, _admin: SuperAdminDep, service: TenantPackageServiceDep
) -> R[TenantPackageResponse]:
    """改套餐。改完菜单不会自动重算已经挂在它上面的租户，那要再点一次同步租户套餐。"""
    view = await service.update(body.package_id, body.to_draft())
    return R.ok(TenantPackageResponse.from_view(view), msg="修改成功")


@router.put(
    "/changeStatus",
    response_model=R[TenantPackageResponse],
    dependencies=[require_perm(TenantPackagePerm.EDIT)],
    summary="租户套餐状态修改",
)
@oper_log(LOG_TITLE, business_type=BusinessType.UPDATE)
async def change_status(
    body: TenantPackageStatusRequest, _admin: SuperAdminDep, service: TenantPackageServiceDep
) -> R[TenantPackageResponse]:
    """停用之后新增租户时选不到它，已经挂在上面的租户不受影响。"""
    view = await service.change_status(body.package_id, body.status)
    return R.ok(TenantPackageResponse.from_view(view), msg="修改成功")


@router.delete(
    "/{package_ids}",
    response_model=R[None],
    dependencies=[require_perm(TenantPackagePerm.REMOVE)],
    summary="删除租户套餐",
)
@oper_log(LOG_TITLE, business_type=BusinessType.DELETE)
async def delete_packages(
    package_ids: PackageIdsPath, _admin: SuperAdminDep, service: TenantPackageServiceDep
) -> R[None]:
    """软删一批套餐。有一条不在库里、或者里面有还挂着租户的，整批都不删。"""
    await service.delete(parse_package_ids(package_ids))
    return R.ok(msg="删除成功")


# 查询接口不标 @oper_log。声明在最后：前面那些固定路径都得先匹配上。
@router.get(
    "/{package_id}",
    response_model=R[TenantPackageResponse],
    dependencies=[require_perm(TenantPackagePerm.QUERY)],
    summary="获取租户套餐详细信息",
)
async def get_package(
    package_id: PackageIdPath, _admin: SuperAdminDep, service: TenantPackageServiceDep
) -> R[TenantPackageResponse]:
    return R.ok(TenantPackageResponse.from_view(await service.get(package_id)))
