"""在线设备的查询和强退。

**这个文件里的声明顺序有意义。** 带固定路径的几条（`/online/others`、`/online/all`、
`/online/user/{user_id}`）都要排在 `/online/{token_id}` 前面：FastAPI 按声明顺序匹配，
反过来的话 others、all、user 会被当成一个 sid 传进去，然后什么都踢不掉。整段约束收在这一个
文件里，中间不会再插进别的路由。

自助和管理端两种受众混在同一组路径下，区别看权限：不挂 `require_perm` 的只动自己的设备，
挂了 `monitor:online:*` 的能看到和踢掉本租户任何人。

**管理端那几条的租户取 `EffectiveTenantDep`，不是会话上那个。** 会话索引的 key 自己
带租户段（`repository.py` 的 `_tenant_key`），拿会话上那个的话超管切了动态租户之后，用户
列表已经是别家的，这张在线列表还是自己家的，强退也踢不到列表里那些人。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from app.core.operlog import BusinessType, oper_log
from app.core.pagination import Page
from app.core.response import R
from app.modules.auth.api.v1.routes.secure_route import SecureRoute
from app.modules.auth.api.v1.schemas import OnlineQuery, UserOnline
from app.modules.auth.constants import OnlinePerm
from app.modules.auth.dependencies import (
    CurrentUserDep,
    EffectiveTenantDep,
    OnlineServiceDep,
    require_perm,
)

# 前缀和 tags 挂在 `__init__.py` 的父路由上，route_class 不从父路由继承，要自己声明
router = APIRouter(route_class=SecureRoute)


# 查询接口不标 @oper_log
@router.get("/online", response_model=R[list[UserOnline]], summary="我的在线设备")
async def list_online(session: CurrentUserDep, service: OnlineServiceDep) -> R[list[UserOnline]]:
    """当前账号还登着的设备，最近登录的排在前面，`isCurrent` 标出本机。"""
    devices = await service.list_devices(session)
    return R.ok([UserOnline.from_device(online, session) for online in devices])


@router.delete("/online/others", response_model=R[int], summary="下线其他设备")
@oper_log("用户认证", business_type=BusinessType.FORCE)
async def kick_other_devices(session: CurrentUserDep, service: OnlineServiceDep) -> R[int]:
    """下线除本机之外的所有设备，返回下线了几台。改完密码、发现账号被别人用着的时候用它。"""
    return R.ok(await service.kick_other_devices(session), msg="已下线其他设备")


# 查询接口不标 @oper_log
@router.get(
    "/online/all",
    response_model=R[Page[UserOnline]],
    dependencies=[require_perm(OnlinePerm.LIST)],
    summary="全站在线会话",
)
async def list_tenant_online(
    query: Annotated[OnlineQuery, Query()],
    tenant_id: EffectiveTenantDep,
    service: OnlineServiceDep,
) -> R[Page[UserOnline]]:
    """当前租户所有还在线的会话，最近登录的在前。

    分页和筛选条件都在 `OnlineQuery` 一个模型里，不能拆成几个参数，理由见那个类。
    """
    result = await service.list_tenant_devices(tenant_id, query.to_filter(), query.to_window())
    return R.ok(Page.from_result(result.map(UserOnline.from_device), query=query))


@router.delete(
    "/online/all/{token_id}",
    response_model=R[None],
    dependencies=[require_perm(OnlinePerm.FORCE_LOGOUT)],
    summary="强退指定会话",
)
@oper_log("用户认证", business_type=BusinessType.FORCE)
async def kick_session(
    token_id: str,
    tenant_id: EffectiveTenantDep,
    service: OnlineServiceDep,
) -> R[None]:
    """强退别人的某一台设备，`token_id` 取自 `GET /auth/online/all` 的同一行。

    挂在 /online/all 下面是因为它踢的就是那张表里的一行；`/online/{token_id}` 是用户下线
    自己的设备，只认自己名下的 sid，两条路的权限和范围都不一样。
    """
    await service.kick_session(tenant_id, token_id)
    return R.ok(msg="已强制下线")


# 查询接口不标 @oper_log
@router.get(
    "/online/user/{user_id}",
    response_model=R[list[UserOnline]],
    dependencies=[require_perm(OnlinePerm.LIST)],
    summary="某账号的在线设备",
)
async def list_user_online(
    user_id: int,
    tenant_id: EffectiveTenantDep,
    service: OnlineServiceDep,
) -> R[list[UserOnline]]:
    """管理端查别人的在线设备。只查得到当前租户的账号，别家的一样回空列表。"""
    devices = await service.list_user_devices(tenant_id, user_id)
    return R.ok([UserOnline.from_device(online) for online in devices])


@router.delete(
    "/online/user/{user_id}",
    response_model=R[int],
    # 踢的是一个账号名下的全部设备，对应 RuoYi 菜单里那条"批量强退"，不是单条强退
    dependencies=[require_perm(OnlinePerm.BATCH_LOGOUT)],
    summary="强退某个账号",
)
@oper_log("用户认证", business_type=BusinessType.FORCE)
async def kick_user(
    user_id: int,
    tenant_id: EffectiveTenantDep,
    service: OnlineServiceDep,
) -> R[int]:
    """把一个账号的全部设备下线，返回下线了几台。停用账号时也该调这个用例。"""
    return R.ok(await service.kick_user(tenant_id, user_id), msg="已强制下线")


@router.delete("/online/{token_id}", response_model=R[None], summary="下线指定设备")
@oper_log("用户认证", business_type=BusinessType.FORCE)
async def kick_device(token_id: str, session: CurrentUserDep, service: OnlineServiceDep) -> R[None]:
    """下线自己名下的某一台设备。那台不在了、或者根本不是自己的，一样回成功。"""
    await service.kick_device(session, token_id)
    return R.ok(msg="已下线该设备")
