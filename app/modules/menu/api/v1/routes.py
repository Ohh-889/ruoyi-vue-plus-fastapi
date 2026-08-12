"""菜单管理 v1 路由。

路径全是驼峰（`getRouters`、`treeselect`、`roleMenuTreeselect`），不是笔误：RuoYi 前端里
写死的就是它们，改成别的写法要两个仓库一起发版。

带固定路径的几条都声明在 `/{menu_id}` 前面。FastAPI 按声明顺序匹配，反过来的话 `list`、
`treeselect` 会被当成菜单 id 传进去，然后一律 422。
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.core.operlog import BusinessType, OperLogRoute, oper_log
from app.core.response import R
from app.modules.auth.dependencies import require_perm, require_role
from app.modules.menu.api.deps import MenuCallerDep
from app.modules.menu.api.v1.schemas import (
    MenuListQuery,
    MenuResponse,
    MenuSaveRequest,
    MenuTreeResponse,
    MenuTreeSelectResponse,
    MenuUpdateRequest,
    RouterResponse,
)
from app.modules.menu.constants import MenuPerm
from app.modules.menu.dependencies import MenuServiceDep
from app.modules.permission.matcher import Mode
from app.modules.role.constants import SUPER_ADMIN_ROLE_KEY, TENANT_ADMIN_ROLE_KEY

router = APIRouter(prefix="/system/menu", tags=["system-menu"], route_class=OperLogRoute)

# 菜单是全平台共用的那一份，改坏了所有租户一起进不了后台，所以写操作只认超管这个身份，
# 不认权限点——权限点是可以配给任何角色的。看的那几条放开到租户管理员，他要照着菜单树给
# 自己家的角色授权。两道门都挂，对齐 RuoYi 那边 @SaCheckRole + @SaCheckPermission。
SUPER_ADMIN_ONLY = require_role(SUPER_ADMIN_ROLE_KEY)
ADMINS_ONLY = require_role(SUPER_ADMIN_ROLE_KEY, TENANT_ADMIN_ROLE_KEY, mode=Mode.OR)

# 逗号分隔的一串菜单 id。格式不对由 FastAPI 直接回 422，不用等到端点里 int() 抛出来变成 500。
MenuIdsPath = Annotated[str, Path(pattern=r"^\d+(,\d+)*$", description="逗号分隔的菜单ID")]


def parse_menu_ids(raw: str) -> list[int]:
    """把路径上的 `1,2,3` 解析成 id 列表。格式由上面那个正则先卡过一道。"""
    return [int(part) for part in raw.split(",")]


# 查询接口不标 @oper_log
# 不加 response_model_exclude_none：空字段由 RouterResponse 自己筛，meta 里的 null 要留着
@router.get("/getRouters", response_model=R[list[RouterResponse]], summary="获取路由信息")
async def get_routers(caller: MenuCallerDep, service: MenuServiceDep) -> R[list[RouterResponse]]:
    """当前登录者的前端路由表。超管拿全量，其余人按角色授权过滤。"""
    routers = await service.routers_of(caller.user_id, unrestricted=caller.is_super_admin)
    return R.ok([RouterResponse.from_view(view) for view in routers])


# 查询接口不标 @oper_log
@router.get(
    "/list",
    response_model=R[list[MenuResponse]],
    dependencies=[ADMINS_ONLY, require_perm(MenuPerm.LIST)],
    summary="获取菜单列表",
)
async def list_menus(
    query: Annotated[MenuListQuery, Query()],
    caller: MenuCallerDep,
    service: MenuServiceDep,
) -> R[list[MenuResponse]]:
    """菜单列表，平铺返回，前端按 parentId 组树。超管拿全量，其余人按角色授权过滤。"""
    menus = await service.list_menus(
        query.to_criteria(), user_id=caller.user_id, unrestricted=caller.is_super_admin
    )
    return R.ok([MenuResponse.from_view(view) for view in menus])


# 查询接口不标 @oper_log
@router.get(
    "/treeselect",
    response_model=R[list[MenuTreeResponse]],
    response_model_exclude_none=True,
    dependencies=[require_perm(MenuPerm.QUERY)],
    summary="获取菜单下拉树列表",
)
async def tree_select(
    query: Annotated[MenuListQuery, Query()],
    caller: MenuCallerDep,
    service: MenuServiceDep,
) -> R[list[MenuTreeResponse]]:
    nodes = await service.tree_select(
        query.to_criteria(), user_id=caller.user_id, unrestricted=caller.is_super_admin
    )
    return R.ok([MenuTreeResponse.from_node(node) for node in nodes])


# 查询接口不标 @oper_log
@router.get(
    "/roleMenuTreeselect/{role_id}",
    response_model=R[MenuTreeSelectResponse],
    response_model_exclude_none=True,
    dependencies=[require_perm(MenuPerm.QUERY)],
    summary="加载对应角色菜单列表树",
)
async def role_menu_tree_select(
    role_id: Annotated[int, Path(gt=0, description="角色ID")],
    caller: MenuCallerDep,
    service: MenuServiceDep,
) -> R[MenuTreeSelectResponse]:
    """菜单树，外加这个角色已经勾中的节点。树按调用者的授权过滤，勾中的不过滤。"""
    selection = await service.role_menu_tree(
        role_id, user_id=caller.user_id, unrestricted=caller.is_super_admin
    )
    return R.ok(MenuTreeSelectResponse.from_selection(selection))


# 查询接口不标 @oper_log
@router.get(
    "/tenantPackageMenuTreeselect/{package_id}",
    response_model=R[MenuTreeSelectResponse],
    response_model_exclude_none=True,
    dependencies=[SUPER_ADMIN_ONLY, require_perm(MenuPerm.QUERY)],
    summary="加载对应租户套餐菜单列表树",
)
async def tenant_package_menu_tree_select(
    package_id: Annotated[int, Path(ge=0, description="租户套餐ID，0 表示新建")],
    service: MenuServiceDep,
) -> R[MenuTreeSelectResponse]:
    """菜单树里不含租户管理那一支，理由见用例。"""
    selection = await service.package_menu_tree(package_id)
    return R.ok(MenuTreeSelectResponse.from_selection(selection))


@router.post(
    "",
    response_model=R[MenuResponse],
    status_code=HTTPStatus.CREATED,
    dependencies=[SUPER_ADMIN_ONLY, require_perm(MenuPerm.ADD)],
    summary="新增菜单",
)
@oper_log("菜单管理", business_type=BusinessType.INSERT)
async def create_menu(body: MenuSaveRequest, service: MenuServiceDep) -> R[MenuResponse]:
    view = await service.create(body.to_draft())
    return R.ok(MenuResponse.from_view(view), msg="新增成功")


@router.put(
    "",
    response_model=R[MenuResponse],
    dependencies=[SUPER_ADMIN_ONLY, require_perm(MenuPerm.EDIT)],
    summary="修改菜单",
)
@oper_log("菜单管理", business_type=BusinessType.UPDATE)
async def update_menu(body: MenuUpdateRequest, service: MenuServiceDep) -> R[MenuResponse]:
    view = await service.update(body.menu_id, body.to_draft())
    return R.ok(MenuResponse.from_view(view), msg="修改成功")


@router.delete(
    "/cascade/{menu_ids}",
    response_model=R[None],
    dependencies=[SUPER_ADMIN_ONLY, require_perm(MenuPerm.REMOVE)],
    summary="批量级联删除菜单",
)
@oper_log("菜单管理", business_type=BusinessType.DELETE)
async def delete_menus(menu_ids: MenuIdsPath, service: MenuServiceDep) -> R[None]:
    """删掉一批菜单，同时解除它们的角色绑定。子菜单要一起传，漏了的会被拦下来。"""
    await service.delete_cascade(parse_menu_ids(menu_ids))
    return R.ok(msg="删除成功")


@router.delete(
    "/{menu_id}",
    response_model=R[None],
    dependencies=[SUPER_ADMIN_ONLY, require_perm(MenuPerm.REMOVE)],
    summary="删除菜单",
)
@oper_log("菜单管理", business_type=BusinessType.DELETE)
async def delete_menu(
    menu_id: Annotated[int, Path(gt=0, description="菜单ID")],
    service: MenuServiceDep,
) -> R[None]:
    await service.delete(menu_id)
    return R.ok(msg="删除成功")


# 查询接口不标 @oper_log。声明在最后：前面那些固定路径都得先匹配上。
@router.get(
    "/{menu_id}",
    response_model=R[MenuResponse],
    dependencies=[ADMINS_ONLY, require_perm(MenuPerm.QUERY)],
    summary="获取菜单详细信息",
)
async def get_menu(
    menu_id: Annotated[int, Path(gt=0, description="菜单ID")],
    service: MenuServiceDep,
) -> R[MenuResponse]:
    return R.ok(MenuResponse.from_view(await service.get(menu_id)))
