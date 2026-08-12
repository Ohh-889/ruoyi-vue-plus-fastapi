"""租户那一半路由，前缀 `/system/tenant`。套餐在 `tenant_package_routes.py`。

**整个路由只在 `TENANT_ENABLED` 打开时挂载**（见 `app/api/v1/router.py`），对应 RuoYi 那个
`@ConditionalOnProperty(value = "tenant.enable", havingValue = "true")`。所以 RuoYi 在
`syncTenantDict` / `syncTenantConfig` 里那句"当前未开启租户模式"这里没有对应物：关着的时候
这几条路径根本不存在，回的是 404 而不是一个 200 包着的错误。

路径沿用 RuoYi 的驼峰写法（`changeStatus`、`syncTenantPackage`），改成别的写法要两个仓库一起
发版。

守卫比别的模块多一层：超管门禁加权限点两个都挂，对应 RuoYi 那边 `@SaCheckRole(SUPER_ADMIN)`
+ `@SaCheckPermission` 两个注解一起用。动态租户切换和两条同步（字典、参数）只有超管门禁，
RuoYi 在那三条上也没挂权限点——它们卡的是身份，不是某个能配给角色的权限。

带固定路径的几条都声明在 `/{record_id}` 前面，`/dynamic/clear` 又声明在 `/dynamic/{tenant_id}`
前面。FastAPI 按声明顺序匹配，反过来的话 `clear` 会被当成租户编号传进去。

新增那条走 `@api_encrypt`：请求体里带着新租户管理员的明文密码。

导出回的是 xlsx 文件流，本模块只有这一条不走 `R` 信封，理由写在 `export_tenants` 上。
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Path, Query
from starlette.responses import Response

from app.core.crypto import api_encrypt
from app.core.excel import XLSX_MEDIA_TYPE, open_workbook, xlsx_response
from app.core.operlog import BusinessType, oper_log
from app.core.pagination import Page
from app.core.response import R
from app.modules.auth.dependencies import SuperAdminDep, require_perm
from app.modules.tenant.api.deps import TenantAdminServiceDep, TenantLabelsDep
from app.modules.tenant.api.v1.routes.secure_route import SecureRoute
from app.modules.tenant.api.v1.schemas import (
    SyncPackageQuery,
    TenantExportRow,
    TenantFilterQuery,
    TenantListQuery,
    TenantResponse,
    TenantSaveRequest,
    TenantStatusRequest,
    TenantUpdateRequest,
)
from app.modules.tenant.constants import MAX_DELETE_IDS, TENANT_ID_LENGTH, TenantPerm
from app.modules.tenant.dependencies import DynamicTenantServiceDep, TenantServiceDep

LOG_TITLE = "租户管理"


router = APIRouter(prefix="/system/tenant", tags=["system-tenant"], route_class=SecureRoute)

# 逗号分隔的一串主键。格式和条数都卡在这里，由 FastAPI 直接回 422：格式不对的话端点里的
# int() 会抛出来变成 500，条数超了则是一个能让数据库卡住的 IN。超了就拒，不静默截断——截断
# 之后接口回的是"删除成功"，而勾中的租户还有一半在列表里。
TenantIdsPath = Annotated[
    str,
    Path(
        pattern=rf"^\d+(,\d+){{0,{MAX_DELETE_IDS - 1}}}$",
        description=f"逗号分隔的主键，最多 {MAX_DELETE_IDS} 个",
    ),
]

RecordIdPath = Annotated[int, Path(gt=0, description="主键")]

TenantIdPath = Annotated[
    str, Path(min_length=1, max_length=TENANT_ID_LENGTH, description="租户编号")
]


def parse_record_ids(raw: str) -> list[int]:
    """把路径上的 `1,2,3` 解析成 id 列表。格式和条数由上面那个正则先卡过一道。"""
    return [int(part) for part in raw.split(",")]


# 查询接口不标 @oper_log
@router.get(
    "/list",
    response_model=R[Page[TenantResponse]],
    dependencies=[require_perm(TenantPerm.LIST)],
    summary="查询租户列表",
)
async def list_tenants(
    query: Annotated[TenantListQuery, Query()],
    _admin: SuperAdminDep,
    service: TenantServiceDep,
) -> R[Page[TenantResponse]]:
    """分页查租户。

    `sys_tenant` 不带隔离列，所以这条接口**不受动态租户影响**：超管切到别家租户之后，这里
    看到的仍然是全部租户，否则他切过去就再也切不回来了。
    """
    result = await service.list_tenants(query.to_criteria(), query.to_window())
    return R.ok(Page.from_result(result.map(TenantResponse.from_view), query=query))


@router.post(
    "/export",
    response_model=None,
    responses={HTTPStatus.OK: {"content": {XLSX_MEDIA_TYPE: {}}, "description": "xlsx 文件"}},
    dependencies=[require_perm(TenantPerm.EXPORT)],
    summary="导出租户列表",
)
@oper_log(LOG_TITLE, business_type=BusinessType.EXPORT)
async def export_tenants(
    query: Annotated[TenantFilterQuery, Query()],
    _admin: SuperAdminDep,
    service: TenantServiceDep,
    labels: TenantLabelsDep,
) -> Response:
    """按列表页的筛选条件导出，筛选和排序和 `/list` 是同一套，但不收分页参数。

    导出的是条件命中的全部数据，收下 current/size 只会让 Swagger 上多出两个填了不生效的
    参数，让人以为能按页导。

    这是本模块唯一不走 `R` 信封的接口：xlsx 是二进制文件，没有信封可包。所以显式写了
    `response_model=None` 并在 `responses` 里声明 content type，Swagger 上画的和真实返回
    仍然是同一件事。

    一页一页取、一页一页写，整张表不进内存。文件落在磁盘上，发完由响应的后台任务删掉。

    文件里带着全平台每一家企业的联系人和电话，下发之前想清楚给谁。
    """
    async with open_workbook(TenantExportRow, sheet_name=LOG_TITLE) as writer:
        async for page in service.iter_export_pages(query.to_criteria()):
            await writer.add([TenantExportRow.from_view(view, labels) for view in page])
    return xlsx_response(writer.path, f"{LOG_TITLE}.xlsx")


@router.post(
    "",
    response_model=R[TenantResponse],
    status_code=HTTPStatus.CREATED,
    dependencies=[require_perm(TenantPerm.ADD)],
    summary="新增租户",
)
@api_encrypt()
@oper_log(LOG_TITLE, business_type=BusinessType.INSERT, exclude_params=["password"])
async def create_tenant(
    body: TenantSaveRequest, _admin: SuperAdminDep, service: TenantAdminServiceDep
) -> R[TenantResponse]:
    """新增租户并把它开通到能登进去：建根部门、管理员角色、管理员账号，灌字典和参数配置。

    整段在一个事务里，中途失败全部回滚。返回的租户编号是服务端生成的，前端要显示给操作者，
    否则新租户的管理员不知道自己登录时该选哪一家。
    """
    view = await service.create(body.to_creation())
    return R.ok(TenantResponse.from_view(view), msg="新增成功")


@router.put(
    "",
    response_model=R[TenantResponse],
    dependencies=[require_perm(TenantPerm.EDIT)],
    summary="修改租户",
)
@oper_log(LOG_TITLE, business_type=BusinessType.UPDATE)
async def update_tenant(
    body: TenantUpdateRequest, _admin: SuperAdminDep, service: TenantAdminServiceDep
) -> R[TenantResponse]:
    """改企业资料。租户编号和套餐不跟着改。"""
    view = await service.update(body.id, body.to_draft())
    return R.ok(TenantResponse.from_view(view), msg="修改成功")


@router.put(
    "/changeStatus",
    response_model=R[TenantResponse],
    dependencies=[require_perm(TenantPerm.EDIT)],
    summary="租户状态修改",
)
@oper_log(LOG_TITLE, business_type=BusinessType.UPDATE)
async def change_status(
    body: TenantStatusRequest, _admin: SuperAdminDep, service: TenantAdminServiceDep
) -> R[TenantResponse]:
    """停用之后这家租户的人登不进来，但已经登进来的不会立刻掉线，见 `change_status`。"""
    view = await service.change_status(body.id, body.status)
    return R.ok(TenantResponse.from_view(view), msg="修改成功")


@router.get("/dynamic/clear", response_model=R[None], summary="清除动态租户")
@oper_log(LOG_TITLE, business_type=BusinessType.UPDATE)
async def clear_dynamic_tenant(admin: SuperAdminDep, service: DynamicTenantServiceDep) -> R[None]:
    """切回自己的租户。没切过也照常成功。

    声明在 `/dynamic/{tenant_id}` 前面：反过来的话 `clear` 会被当成租户编号传进去。
    """
    await service.clear(admin.user_id)
    return R.ok(msg="操作成功")


@router.get("/dynamic/{tenant_id}", response_model=R[None], summary="动态切换租户")
@oper_log(LOG_TITLE, business_type=BusinessType.UPDATE)
async def switch_dynamic_tenant(
    tenant_id: TenantIdPath, admin: SuperAdminDep, service: DynamicTenantServiceDep
) -> R[None]:
    """把自己的数据视角切到这家租户，一直有效到显式清除。

    只影响后续请求看到哪家的数据，不改身份和权限。切过去之后要记得切回来——它没有过期时间，
    忘了清的话下一次登录进来看到的还是别人家的数据。
    """
    await service.switch(admin.user_id, tenant_id)
    return R.ok(msg="操作成功")


@router.get(
    "/syncTenantPackage",
    response_model=R[None],
    dependencies=[require_perm(TenantPerm.EDIT)],
    summary="同步租户套餐",
)
@oper_log(LOG_TITLE, business_type=BusinessType.UPDATE)
async def sync_tenant_package(
    query: Annotated[SyncPackageQuery, Query()],
    _admin: SuperAdminDep,
    service: TenantAdminServiceDep,
) -> R[None]:
    """套餐内容变了之后，把这家租户所有角色的菜单授权重算一遍。

    管理员角色整体换成套餐里那批菜单，其余角色只做减法。
    """
    await service.sync_package(query.tenant_id, query.package_id)
    return R.ok(msg="同步成功")


@router.get("/syncTenantDict", response_model=R[None], summary="同步租户字典")
@oper_log(LOG_TITLE, business_type=BusinessType.INSERT)
async def sync_tenant_dict(_admin: SuperAdminDep, service: TenantAdminServiceDep) -> R[None]:
    """把默认租户的字典补进所有正常状态的租户，已经有的不动。"""
    await service.sync_dicts()
    return R.ok(msg="同步租户字典成功")


@router.get("/syncTenantConfig", response_model=R[None], summary="同步租户参数配置")
@oper_log(LOG_TITLE, business_type=BusinessType.INSERT)
async def sync_tenant_config(_admin: SuperAdminDep, service: TenantAdminServiceDep) -> R[None]:
    """把默认租户的参数配置补进所有正常状态的租户，已经有的不动。"""
    await service.sync_configs()
    return R.ok(msg="同步租户参数配置成功")


@router.delete(
    "/{record_ids}",
    response_model=R[None],
    dependencies=[require_perm(TenantPerm.REMOVE)],
    summary="删除租户",
)
@oper_log(LOG_TITLE, business_type=BusinessType.DELETE)
async def delete_tenants(
    record_ids: TenantIdsPath, _admin: SuperAdminDep, service: TenantAdminServiceDep
) -> R[None]:
    """软删一批租户。有一条不在库里、或者里面有管理租户，整批都不删。

    租户名下的用户和业务数据一行不动，编号也不回收，见 `TenantAdminService.delete`。
    """
    await service.delete(parse_record_ids(record_ids))
    return R.ok(msg="删除成功")


# 查询接口不标 @oper_log。声明在最后：前面那些固定路径都得先匹配上。
@router.get(
    "/{record_id}",
    response_model=R[TenantResponse],
    dependencies=[require_perm(TenantPerm.QUERY)],
    summary="获取租户详细信息",
)
async def get_tenant(
    record_id: RecordIdPath, _admin: SuperAdminDep, service: TenantServiceDep
) -> R[TenantResponse]:
    return R.ok(TenantResponse.from_view(await service.get(record_id)))
