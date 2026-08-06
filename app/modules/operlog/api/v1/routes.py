"""操作日志 v1 路由。

路径沿用 RuoYi 的 `/monitor/operlog`，前端里写死的就是它。

只有查、删、清空三条。**没有新增和修改**：日志由 `@oper_log` 采集，能手工补一条或者改一条的
审计记录不叫审计记录。Excel 导出那条还没迁（见 README 的已知缺口）。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.core.operlog import BusinessType, OperLogRoute, oper_log
from app.core.pagination import Page
from app.core.response import R
from app.modules.auth.api.deps import SuperAdminDep
from app.modules.operlog.api.deps import OperLogServiceDep
from app.modules.operlog.api.v1.schemas import OperLogListQuery, OperLogResponse

router = APIRouter(prefix="/monitor/operlog", tags=["monitor-operlog"], route_class=OperLogRoute)

# 逗号分隔的一串日志 id。格式不对由 FastAPI 直接回 422，不用等到端点里 int() 抛出来变成 500。
OperIdsPath = Annotated[str, Path(pattern=r"^\d+(,\d+)*$", description="逗号分隔的日志ID")]


def parse_oper_ids(raw: str) -> list[int]:
    """把路径上的 `1,2,3` 解析成 id 列表。格式由上面那个正则先卡过一道。"""
    return [int(part) for part in raw.split(",")]


# 查询接口不标 @oper_log
@router.get("/list", response_model=R[Page[OperLogResponse]], summary="获取操作日志记录列表")
async def list_oper_logs(
    query: Annotated[OperLogListQuery, Query()],
    _admin: SuperAdminDep,
    service: OperLogServiceDep,
) -> R[Page[OperLogResponse]]:
    """查询当前租户的操作日志；权限点模块接入前由超级管理员门禁代管。"""
    result = await service.list_oper_logs(query.to_criteria(), query.to_window())
    return R.ok(Page.from_result(result.map(OperLogResponse.from_view), query=query))


# 声明在 /{oper_ids} 前面：那条虽然只收数字，但顺序反过来读代码的人得自己去推断为什么不冲突。
@router.delete("/clean", response_model=R[None], summary="清理操作日志记录")
@oper_log("操作日志", business_type=BusinessType.CLEAN)
async def clean_oper_logs(_admin: SuperAdminDep, service: OperLogServiceDep) -> R[None]:
    """清空当前租户的操作日志。

    清完表里立刻又有一条日志，就是这次清空自己的记录（RuoYi 也一样）。

    RuoYi 在这条接口上挂了分布式锁（`@Lock4j`），本项目还没有锁设施。并发点两次的后果是白删
    一遍，删不掉别人的东西，所以先不挡。
    """
    await service.clean()
    return R.ok(msg="清空成功")


@router.delete("/{oper_ids}", response_model=R[None], summary="批量删除操作日志记录")
@oper_log("操作日志", business_type=BusinessType.DELETE)
async def delete_oper_logs(
    oper_ids: OperIdsPath, _admin: SuperAdminDep, service: OperLogServiceDep
) -> R[None]:
    """删一批日志。有一条不在库里就整批都不删。"""
    await service.delete(parse_oper_ids(oper_ids))
    return R.ok(msg="删除成功")
