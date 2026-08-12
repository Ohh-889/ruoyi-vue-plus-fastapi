"""字典数据的 v1 路由。

`/type/{dict_type}` 是前端最常打的那个接口：每个页面渲染下拉框和表格标签前都要按类型取一次。
它只挂 `CurrentUserDep`，不要超管——所有登录用户都得用。但**登录这一层不能省**：租户条件靠
当前会话补，不挂的话这个端点回的是所有租户的字典。

固定路径都声明在 `/{dict_code}` 前面，理由同字典类型那个模块。

导出回的是 xlsx 文件流，本模块只有这一条不走 `R` 信封，理由写在 `export_dict_data` 上。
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
from app.modules.auth.dependencies import CurrentUserDep, require_perm
from app.modules.dict.api.deps import DictDataServiceDep, DictLabelsDep
from app.modules.dict.api.v1.schemas import (
    DictDataExportRow,
    DictDataFilterQuery,
    DictDataListQuery,
    DictDataResponse,
    DictDataSaveRequest,
    DictDataUpdateRequest,
)
from app.modules.dict.constants import DICT_TYPE_MAX_LENGTH, DICT_TYPE_PATTERN, DictPerm

router = APIRouter(prefix="/system/dict/data", tags=["system-dict-data"], route_class=OperLogRoute)

DictCodesPath = Annotated[str, Path(pattern=r"^\d+(,\d+)*$", description="逗号分隔的字典编码")]


def parse_dict_codes(raw: str) -> list[int]:
    """把路径上的 `1,2,3` 解析成 id 列表。格式由上面那个正则先卡过一道。"""
    return [int(part) for part in raw.split(",")]


# 查询接口不标 @oper_log
@router.get(
    "/list",
    response_model=R[Page[DictDataResponse]],
    dependencies=[require_perm(DictPerm.LIST)],
    summary="获取字典数据列表",
)
async def list_dict_data(
    query: Annotated[DictDataListQuery, Query()],
    service: DictDataServiceDep,
) -> R[Page[DictDataResponse]]:
    """字典管理页在用。"""
    result = await service.list_data(query.to_criteria(), query.to_window())
    return R.ok(Page.from_result(result.map(DictDataResponse.from_view), query=query))


@router.get(
    "/type/{dict_type}",
    response_model=R[list[DictDataResponse]],
    summary="根据字典类型查询字典数据",
)
async def list_dict_data_by_type(
    dict_type: Annotated[
        str,
        Path(
            max_length=DICT_TYPE_MAX_LENGTH,
            pattern=DICT_TYPE_PATTERN,
            description="字典类型",
        ),
    ],
    _user: CurrentUserDep,
    service: DictDataServiceDep,
) -> R[list[DictDataResponse]]:
    """前端渲染下拉框和标签用的接口，走缓存。

    没配过的类型回空列表而不是 404：前端拿它渲染选项，一个还没配数据的类型不该让整个页面报错。
    """
    views = await service.data_of_type(dict_type)
    return R.ok([DictDataResponse.from_view(view) for view in views])


@router.post(
    "/export",
    response_model=None,
    responses={HTTPStatus.OK: {"content": {XLSX_MEDIA_TYPE: {}}, "description": "xlsx 文件"}},
    dependencies=[require_perm(DictPerm.EXPORT)],
    summary="导出字典数据列表",
)
@oper_log("字典数据", business_type=BusinessType.EXPORT)
async def export_dict_data(
    query: Annotated[DictDataFilterQuery, Query()],
    service: DictDataServiceDep,
    labels: DictLabelsDep,
) -> Response:
    """按列表页的筛选条件导出，筛选项和 `/list` 是同一套，但不收分页。

    导出的是筛选条件命中的全部数据，收下 `current` / `size` 也不会生效，只会让 Swagger 上多出
    两个填了没用的参数。翻页在 `iter_export_pages` 里自己做。

    这是本模块唯一不走 `R` 信封的接口：xlsx 是二进制文件，没有信封可包。所以显式写了
    `response_model=None` 并在 `responses` 里声明 content type，Swagger 上画的和真实返回
    仍然是同一件事。

    一页一页取、一页一页写，整张表不进内存。文件落在磁盘上，发完由响应的后台任务删掉。
    """
    async with open_workbook(DictDataExportRow, sheet_name="字典数据") as writer:
        async for page in service.iter_export_pages(query.to_criteria()):
            await writer.add([DictDataExportRow.from_view(view, labels) for view in page])
    return xlsx_response(writer.path, "字典数据.xlsx")


@router.post(
    "",
    response_model=R[DictDataResponse],
    status_code=HTTPStatus.CREATED,
    dependencies=[require_perm(DictPerm.ADD)],
    summary="新增字典数据",
)
@oper_log("字典数据", business_type=BusinessType.INSERT)
async def create_dict_data(
    body: DictDataSaveRequest, service: DictDataServiceDep
) -> R[DictDataResponse]:
    view = await service.create_data(body.to_draft())
    return R.ok(DictDataResponse.from_view(view), msg="新增成功")


@router.put(
    "",
    response_model=R[DictDataResponse],
    dependencies=[require_perm(DictPerm.EDIT)],
    summary="修改字典数据",
)
@oper_log("字典数据", business_type=BusinessType.UPDATE)
async def update_dict_data(
    body: DictDataUpdateRequest, service: DictDataServiceDep
) -> R[DictDataResponse]:
    view = await service.update_data(body.dict_code, body.to_draft())
    return R.ok(DictDataResponse.from_view(view), msg="修改成功")


@router.delete(
    "/{dict_codes}",
    response_model=R[None],
    dependencies=[require_perm(DictPerm.REMOVE)],
    summary="删除字典数据",
)
@oper_log("字典数据", business_type=BusinessType.DELETE)
async def delete_dict_data(dict_codes: DictCodesPath, service: DictDataServiceDep) -> R[None]:
    """删一批字典数据。有一条不在库里就整批都不删。"""
    await service.delete_data(parse_dict_codes(dict_codes))
    return R.ok(msg="删除成功")


# 查询接口不标 @oper_log。声明在最后：前面那些固定路径得先匹配上。
@router.get(
    "/{dict_code}",
    response_model=R[DictDataResponse],
    dependencies=[require_perm(DictPerm.QUERY)],
    summary="获取字典数据详细信息",
)
async def get_dict_data(
    dict_code: Annotated[int, Path(gt=0, description="字典编码")],
    service: DictDataServiceDep,
) -> R[DictDataResponse]:
    return R.ok(DictDataResponse.from_view(await service.get_data(dict_code)))
