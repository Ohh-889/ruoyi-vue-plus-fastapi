"""操作日志 v1 路由。

路径沿用 RuoYi 的 `/monitor/operlog`，前端里写死的就是它。

只有查、导、删、清空四条。**没有新增和修改**：日志由 `@oper_log` 采集，能手工补一条或者改
一条的审计记录不叫审计记录。

导出回的是 xlsx 文件流，本模块只有这一条不走 `R` 信封，理由写在 `export_oper_logs` 上。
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
from app.modules.operlog.api.deps import OperLogLabelsDep, OperLogServiceDep
from app.modules.operlog.api.v1.schemas import (
    OperLogExportRow,
    OperLogFilterQuery,
    OperLogListQuery,
    OperLogResponse,
)
from app.modules.operlog.constants import OperLogPerm

router = APIRouter(prefix="/monitor/operlog", tags=["monitor-operlog"], route_class=OperLogRoute)

# 逗号分隔的一串日志 id。格式不对由 FastAPI 直接回 422，不用等到端点里 int() 抛出来变成 500。
OperIdsPath = Annotated[str, Path(pattern=r"^\d+(,\d+)*$", description="逗号分隔的日志ID")]


def parse_oper_ids(raw: str) -> list[int]:
    """把路径上的 `1,2,3` 解析成 id 列表。格式由上面那个正则先卡过一道。"""
    return [int(part) for part in raw.split(",")]


# 查询接口不标 @oper_log
@router.get(
    "/list",
    response_model=R[Page[OperLogResponse]],
    dependencies=[require_perm(OperLogPerm.LIST)],
    summary="获取操作日志记录列表",
)
async def list_oper_logs(
    query: Annotated[OperLogListQuery, Query()],
    service: OperLogServiceDep,
) -> R[Page[OperLogResponse]]:
    """查询当前租户的操作日志。"""
    result = await service.list_oper_logs(query.to_criteria(), query.to_window())
    return R.ok(Page.from_result(result.map(OperLogResponse.from_view), query=query))


@router.post(
    "/export",
    response_model=None,
    responses={HTTPStatus.OK: {"content": {XLSX_MEDIA_TYPE: {}}, "description": "xlsx 文件"}},
    dependencies=[require_perm(OperLogPerm.EXPORT)],
    summary="导出操作日志记录列表",
)
@oper_log("操作日志", business_type=BusinessType.EXPORT)
async def export_oper_logs(
    query: Annotated[OperLogFilterQuery, Query()],
    service: OperLogServiceDep,
    labels: OperLogLabelsDep,
) -> Response:
    """按列表页的筛选条件导出，筛选和排序和 `/list` 是同一套，但不收分页参数。

    导出的是条件命中的全部数据，收下 current/size 只会让 Swagger 上多出两个填了不生效的
    参数，让人以为能按页导。要"只导这几行"得靠一批显式的 id，不能靠列表页翻到第几页。

    这是本模块唯一不走 `R` 信封的接口：xlsx 是二进制文件，没有信封可包。所以显式写了
    `response_model=None` 并在 `responses` 里声明 content type，Swagger 上画的和真实返回
    仍然是同一件事。

    一页一页取、一页一页写，整张表不进内存。文件落在磁盘上，发完由响应的后台任务删掉。
    """
    async with open_workbook(OperLogExportRow, sheet_name="操作日志") as writer:
        async for page in service.iter_export_pages(query.to_criteria()):
            await writer.add([OperLogExportRow.from_view(view, labels) for view in page])
    return xlsx_response(writer.path, "操作日志.xlsx")


# 声明在 /{oper_ids} 前面：那条虽然只收数字，但顺序反过来读代码的人得自己去推断为什么不冲突。
@router.delete(
    "/clean",
    response_model=R[None],
    dependencies=[require_perm(OperLogPerm.REMOVE)],
    summary="清理操作日志记录",
)
@oper_log("操作日志", business_type=BusinessType.CLEAN)
async def clean_oper_logs(service: OperLogServiceDep) -> R[None]:
    """清空当前租户的操作日志。

    清完表里立刻又有一条日志，就是这次清空自己的记录（RuoYi 也一样）。

    RuoYi 在这条接口上挂了分布式锁（`@Lock4j`），本项目还没有锁设施。并发点两次的后果是白删
    一遍，删不掉别人的东西，所以先不挡。
    """
    await service.clean()
    return R.ok(msg="清空成功")


@router.delete(
    "/{oper_ids}",
    response_model=R[None],
    dependencies=[require_perm(OperLogPerm.REMOVE)],
    summary="批量删除操作日志记录",
)
@oper_log("操作日志", business_type=BusinessType.DELETE)
async def delete_oper_logs(oper_ids: OperIdsPath, service: OperLogServiceDep) -> R[None]:
    """删一批日志。有一条不在库里就整批都不删。"""
    await service.delete(parse_oper_ids(oper_ids))
    return R.ok(msg="删除成功")
