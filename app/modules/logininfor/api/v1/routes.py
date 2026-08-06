"""登录日志管理 v1 路由。

路径沿用 RuoYi 的 `/monitor/logininfor`，前端不用改。RuoYi 同一个 Controller 上的
`GET /unlock/{userName}` 不在这里：它删的是登录失败计数，那个计数器、它的 key 格式和有效期
都归 auth 模块，接口跟着落在 `/auth/lockout/{identity}`。

`/clean` 声明在 `/{info_ids}` 前面。FastAPI 按声明顺序匹配，反过来的话 `clean` 会先撞上那条
路径，然后一律 422。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.core.operlog import BusinessType, OperLogRoute, oper_log
from app.core.pagination import Page
from app.core.response import R
from app.modules.auth.api.deps import SuperAdminDep
from app.modules.logininfor.api.v1.schemas import LoginInfoListQuery, LoginInfoResponse
from app.modules.logininfor.dependencies import LoginInfoServiceDep

router = APIRouter(
    prefix="/monitor/logininfor", tags=["monitor-logininfor"], route_class=OperLogRoute
)

# 逗号分隔的一串访问 id。格式不对由 FastAPI 直接回 422，不用等到端点里 int() 抛出来变成 500。
InfoIdsPath = Annotated[str, Path(pattern=r"^\d+(,\d+)*$", description="逗号分隔的访问ID")]


def parse_info_ids(raw: str) -> list[int]:
    """把路径上的 `1,2,3` 解析成 id 列表。格式由上面那个正则先卡过一道。"""
    return [int(part) for part in raw.split(",")]


# 查询接口不标 @oper_log
@router.get("/list", response_model=R[Page[LoginInfoResponse]], summary="获取系统访问记录列表")
async def list_login_info(
    query: Annotated[LoginInfoListQuery, Query()],
    _admin: SuperAdminDep,
    service: LoginInfoServiceDep,
) -> R[Page[LoginInfoResponse]]:
    """查询当前租户的登录日志；权限点模块接入前由超级管理员门禁代管。"""
    result = await service.list_logins(query.to_criteria(), query.to_window())
    return R.ok(Page.from_result(result.map(LoginInfoResponse.from_view), query=query))


# 声明在 /{info_ids} 前面：那条虽然只收数字，但顺序反过来读代码的人得自己去推断为什么不冲突。
@router.delete("/clean", response_model=R[None], summary="清理系统访问记录")
@oper_log("登录日志", business_type=BusinessType.CLEAN)
async def clean_login_info(_admin: SuperAdminDep, service: LoginInfoServiceDep) -> R[None]:
    """清空当前租户的登录日志。

    RuoYi 在这条接口上挂了分布式锁（`@Lock4j`），本项目还没有锁设施。并发点两次的后果是白删
    一遍，删不掉别人的东西，所以先不挡。
    """
    await service.clean()
    return R.ok(msg="清空成功")


@router.delete("/{info_ids}", response_model=R[None], summary="批量删除登录日志")
@oper_log("登录日志", business_type=BusinessType.DELETE)
async def delete_login_info(
    info_ids: InfoIdsPath, _admin: SuperAdminDep, service: LoginInfoServiceDep
) -> R[None]:
    """删一批登录日志。有一条不在库里就整批都不删。"""
    await service.delete(parse_info_ids(info_ids))
    return R.ok(msg="删除成功")
