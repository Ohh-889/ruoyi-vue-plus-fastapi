"""客户端管理 v1 路由。

路径沿用 RuoYi 的驼峰写法（`changeStatus`），改成别的写法要两个仓库一起发版。

带固定路径的几条都声明在 `/{record_id}` 前面。FastAPI 按声明顺序匹配，反过来的话 `list`
会被当成主键传进去，然后一律 422。

导出回的是 xlsx 文件流，本模块只有这一条不走 `R` 信封，理由写在 `export_clients` 上。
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
from app.modules.client.api.deps import (
    ClientAdminServiceDep,
    ClientLabelsDep,
    ClientServiceDep,
)
from app.modules.client.api.v1.schemas import (
    ClientExportRow,
    ClientFilterQuery,
    ClientListQuery,
    ClientResponse,
    ClientSaveRequest,
    ClientStatusRequest,
    ClientUpdateRequest,
)
from app.modules.client.constants import ClientPerm

router = APIRouter(prefix="/system/client", tags=["system-client"], route_class=OperLogRoute)

# 逗号分隔的一串主键。格式不对由 FastAPI 直接回 422，不用等到端点里 int() 抛出来变成 500。
ClientIdsPath = Annotated[str, Path(pattern=r"^\d+(,\d+)*$", description="逗号分隔的主键")]

RecordIdPath = Annotated[int, Path(gt=0, description="主键")]


def parse_record_ids(raw: str) -> list[int]:
    """把路径上的 `1,2,3` 解析成 id 列表。格式由上面那个正则先卡过一道。"""
    return [int(part) for part in raw.split(",")]


# 查询接口不标 @oper_log
@router.get(
    "/list",
    response_model=R[Page[ClientResponse]],
    dependencies=[require_perm(ClientPerm.LIST)],
    summary="获取客户端列表",
)
async def list_clients(
    query: Annotated[ClientListQuery, Query()],
    service: ClientServiceDep,
) -> R[Page[ClientResponse]]:
    """查询授权客户端。"""
    result = await service.list_clients(query.to_criteria(), query.to_window())
    return R.ok(Page.from_result(result.map(ClientResponse.from_view), query=query))


@router.post(
    "/export",
    response_model=None,
    responses={HTTPStatus.OK: {"content": {XLSX_MEDIA_TYPE: {}}, "description": "xlsx 文件"}},
    dependencies=[require_perm(ClientPerm.EXPORT)],
    summary="导出客户端列表",
)
@oper_log("客户端管理", business_type=BusinessType.EXPORT)
async def export_clients(
    query: Annotated[ClientFilterQuery, Query()],
    service: ClientServiceDep,
    labels: ClientLabelsDep,
) -> Response:
    """按列表页的筛选条件导出，筛选和排序和 `/list` 是同一套，但不收分页参数。

    导出的是条件命中的全部数据，收下 current/size 只会让 Swagger 上多出两个填了不生效的
    参数，让人以为能按页导。

    这是本模块唯一不走 `R` 信封的接口：xlsx 是二进制文件，没有信封可包。所以显式写了
    `response_model=None` 并在 `responses` 里声明 content type，Swagger 上画的和真实返回
    仍然是同一件事。

    一页一页取、一页一页写，整张表不进内存。文件落在磁盘上，发完由响应的后台任务删掉。

    文件里带着明文的客户端秘钥（RuoYi 的 SysClientVo 也导这一列），下发之前想清楚给谁。
    """
    async with open_workbook(ClientExportRow, sheet_name="客户端管理") as writer:
        async for page in service.iter_export_pages(query.to_criteria()):
            await writer.add([ClientExportRow.from_view(view, labels) for view in page])
    return xlsx_response(writer.path, "客户端管理.xlsx")


@router.post(
    "",
    response_model=R[ClientResponse],
    status_code=HTTPStatus.CREATED,
    dependencies=[require_perm(ClientPerm.ADD)],
    summary="新增客户端",
)
@oper_log("客户端管理", business_type=BusinessType.INSERT)
async def create_client(
    body: ClientSaveRequest, service: ClientAdminServiceDep
) -> R[ClientResponse]:
    view = await service.create(body.to_draft())
    return R.ok(ClientResponse.from_view(view), msg="新增成功")


@router.put(
    "",
    response_model=R[ClientResponse],
    dependencies=[require_perm(ClientPerm.EDIT)],
    summary="修改客户端",
)
@oper_log("客户端管理", business_type=BusinessType.UPDATE)
async def update_client(
    body: ClientUpdateRequest, service: ClientAdminServiceDep
) -> R[ClientResponse]:
    """改 key 和秘钥不会重算 client_id，已经装出去的端不受影响。"""
    view = await service.update(body.id, body.to_draft())
    return R.ok(ClientResponse.from_view(view), msg="修改成功")


@router.put(
    "/changeStatus",
    response_model=R[ClientResponse],
    dependencies=[require_perm(ClientPerm.EDIT)],
    summary="客户端状态修改",
)
@oper_log("客户端管理", business_type=BusinessType.UPDATE)
async def change_status(
    body: ClientStatusRequest, service: ClientAdminServiceDep
) -> R[ClientResponse]:
    view = await service.change_status(body.client_id, body.status)
    return R.ok(ClientResponse.from_view(view), msg="修改成功")


@router.delete(
    "/{record_ids}",
    response_model=R[None],
    dependencies=[require_perm(ClientPerm.REMOVE)],
    summary="删除客户端",
)
@oper_log("客户端管理", business_type=BusinessType.DELETE)
async def delete_clients(record_ids: ClientIdsPath, service: ClientAdminServiceDep) -> R[None]:
    """删一批客户端。有一条不在库里整批都不删。

    删掉之后从这个端来的登录一律被拒，但已经登进来的人不会立刻掉线，见
    `ClientAdminService.change_status`。
    """
    await service.delete(parse_record_ids(record_ids))
    return R.ok(msg="删除成功")


# 查询接口不标 @oper_log。声明在最后：前面那些固定路径都得先匹配上。
@router.get(
    "/{record_id}",
    response_model=R[ClientResponse],
    dependencies=[require_perm(ClientPerm.QUERY)],
    summary="获取客户端详细信息",
)
async def get_client(record_id: RecordIdPath, service: ClientServiceDep) -> R[ClientResponse]:
    return R.ok(ClientResponse.from_view(await service.get(record_id)))
