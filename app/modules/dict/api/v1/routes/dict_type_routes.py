"""字典类型的 v1 路由。

固定路径（`/list`、`/optionselect`、`/refreshCache`）都声明在 `/{dict_id}` 前面。FastAPI 按声明
顺序匹配，反过来的话 `list` 会被当成字典 id 传进去，然后一律 422。

导出回的是 xlsx 文件流，本模块只有这一条不走 `R` 信封，理由写在 `export_dict_types` 上。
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
from app.modules.auth.dependencies import SuperAdminDep
from app.modules.dict.api.deps import DictTypeServiceDep
from app.modules.dict.api.v1.schemas import (
    DictTypeExportRow,
    DictTypeFilterQuery,
    DictTypeListQuery,
    DictTypeResponse,
    DictTypeSaveRequest,
    DictTypeUpdateRequest,
)

router = APIRouter(prefix="/system/dict/type", tags=["system-dict-type"], route_class=OperLogRoute)

# 逗号分隔的一串字典 id。格式不对由 FastAPI 直接回 422，不用等到端点里 int() 抛出来变成 500。
DictIdsPath = Annotated[str, Path(pattern=r"^\d+(,\d+)*$", description="逗号分隔的字典主键")]


def parse_dict_ids(raw: str) -> list[int]:
    """把路径上的 `1,2,3` 解析成 id 列表。格式由上面那个正则先卡过一道。"""
    return [int(part) for part in raw.split(",")]


# 查询接口不标 @oper_log
@router.get("/list", response_model=R[Page[DictTypeResponse]], summary="获取字典类型列表")
async def list_dict_types(
    query: Annotated[DictTypeListQuery, Query()],
    _admin: SuperAdminDep,
    service: DictTypeServiceDep,
) -> R[Page[DictTypeResponse]]:
    """查询当前租户的字典类型；权限点模块接入前由超级管理员门禁代管。"""
    result = await service.list_types(query.to_criteria(), query.to_window())
    return R.ok(Page.from_result(result.map(DictTypeResponse.from_view), query=query))


@router.get(
    "/optionselect", response_model=R[list[DictTypeResponse]], summary="获取字典类型选择框列表"
)
async def list_dict_type_options(
    _admin: SuperAdminDep, service: DictTypeServiceDep
) -> R[list[DictTypeResponse]]:
    """字典类型下拉框，字典数据页选类型时用。类型是配置数据，量级是几十条，不分页。"""
    views = await service.all_types()
    return R.ok([DictTypeResponse.from_view(view) for view in views])


@router.post(
    "/export",
    response_model=None,
    responses={HTTPStatus.OK: {"content": {XLSX_MEDIA_TYPE: {}}, "description": "xlsx 文件"}},
    summary="导出字典类型列表",
)
@oper_log("字典类型", business_type=BusinessType.EXPORT)
async def export_dict_types(
    query: Annotated[DictTypeFilterQuery, Query()],
    _admin: SuperAdminDep,
    service: DictTypeServiceDep,
) -> Response:
    """按列表页的筛选条件导出，筛选项和 `/list` 是同一套，但不收分页。

    导出的是筛选条件命中的全部数据，收下 `current` / `size` 也不会生效，只会让 Swagger 上多出
    两个填了没用的参数。翻页在 `iter_export_pages` 里自己做。

    这是本模块唯一不走 `R` 信封的接口：xlsx 是二进制文件，没有信封可包。所以显式写了
    `response_model=None` 并在 `responses` 里声明 content type，Swagger 上画的和真实返回
    仍然是同一件事。

    一页一页取、一页一页写，整张表不进内存。文件落在磁盘上，发完由响应的后台任务删掉。
    """
    async with open_workbook(DictTypeExportRow, sheet_name="字典类型") as writer:
        async for page in service.iter_export_pages(query.to_criteria()):
            await writer.add([DictTypeExportRow.from_view(view) for view in page])
    return xlsx_response(writer.path, "字典类型.xlsx")


@router.post(
    "",
    response_model=R[DictTypeResponse],
    status_code=HTTPStatus.CREATED,
    summary="新增字典类型",
)
@oper_log("字典类型", business_type=BusinessType.INSERT)
async def create_dict_type(
    body: DictTypeSaveRequest, _admin: SuperAdminDep, service: DictTypeServiceDep
) -> R[DictTypeResponse]:
    view = await service.create_type(body.to_draft())
    return R.ok(DictTypeResponse.from_view(view), msg="新增成功")


@router.put("", response_model=R[DictTypeResponse], summary="修改字典类型")
@oper_log("字典类型", business_type=BusinessType.UPDATE)
async def update_dict_type(
    body: DictTypeUpdateRequest, _admin: SuperAdminDep, service: DictTypeServiceDep
) -> R[DictTypeResponse]:
    """改类型名会把该类型下的字典数据一起改过去，见 `DictTypeService.update_type`。"""
    view = await service.update_type(body.dict_id, body.to_draft())
    return R.ok(DictTypeResponse.from_view(view), msg="修改成功")


@router.delete("/refreshCache", response_model=R[None], summary="刷新字典缓存")
@oper_log("字典类型", business_type=BusinessType.CLEAN)
async def refresh_dict_cache(_admin: SuperAdminDep, service: DictTypeServiceDep) -> R[None]:
    """清掉本租户的字典缓存。正常路径下用不到，是直接改库之后的兜底开关。"""
    await service.refresh_cache()
    return R.ok(msg="刷新成功")


@router.delete("/{dict_ids}", response_model=R[None], summary="删除字典类型")
@oper_log("字典类型", business_type=BusinessType.DELETE)
async def delete_dict_types(
    dict_ids: DictIdsPath, _admin: SuperAdminDep, service: DictTypeServiceDep
) -> R[None]:
    """删一批字典类型。有一条不在库里、或者下面还有字典数据，就整批都不删。"""
    await service.delete_types(parse_dict_ids(dict_ids))
    return R.ok(msg="删除成功")


# 查询接口不标 @oper_log。声明在最后：前面那些固定路径得先匹配上。
@router.get("/{dict_id}", response_model=R[DictTypeResponse], summary="获取字典类型详细信息")
async def get_dict_type(
    dict_id: Annotated[int, Path(gt=0, description="字典主键")],
    _admin: SuperAdminDep,
    service: DictTypeServiceDep,
) -> R[DictTypeResponse]:
    return R.ok(DictTypeResponse.from_view(await service.get_type(dict_id)))
