"""参数配置管理 v1 路由。

固定路径（`/list`、`/export`、`/configKey/...`、`/updateByKey`、`/refreshCache`）都声明在
`/{config_id}` 和 `/{config_ids}` 前面。FastAPI 按声明顺序匹配，反过来的话 `refreshCache` 会被
当成一串参数 id 传进去，然后一律 422。

导出回的是 xlsx 文件流，本模块只有这一条不走 `R` 信封，理由写在 `export_configs` 上。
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
from app.modules.config.api.deps import ConfigLabelsDep
from app.modules.config.api.v1.schemas import (
    ConfigExportRow,
    ConfigFilterQuery,
    ConfigListQuery,
    ConfigResponse,
    ConfigSaveRequest,
    ConfigUpdateRequest,
    ConfigValueUpdateRequest,
)
from app.modules.config.constants import CONFIG_KEY_MAX_LENGTH, ConfigPerm
from app.modules.config.dependencies import ConfigServiceDep

router = APIRouter(prefix="/system/config", tags=["system-config"], route_class=OperLogRoute)

# 逗号分隔的一串参数 id。格式不对由 FastAPI 直接回 422，不用等到端点里 int() 抛出来变成 500。
ConfigIdsPath = Annotated[str, Path(pattern=r"^\d+(,\d+)*$", description="逗号分隔的参数主键")]


def parse_config_ids(raw: str) -> list[int]:
    """把路径上的 `1,2,3` 解析成 id 列表。格式由上面那个正则先卡过一道。"""
    return [int(part) for part in raw.split(",")]


# 查询接口不标 @oper_log
@router.get(
    "/list",
    response_model=R[Page[ConfigResponse]],
    dependencies=[require_perm(ConfigPerm.LIST)],
    summary="获取参数配置列表",
)
async def list_configs(
    query: Annotated[ConfigListQuery, Query()],
    service: ConfigServiceDep,
) -> R[Page[ConfigResponse]]:
    """查询当前租户的参数。"""
    result = await service.list_configs(query.to_criteria(), query.to_window())
    return R.ok(Page.from_result(result.map(ConfigResponse.from_view), query=query))


@router.post(
    "/export",
    response_model=None,
    responses={HTTPStatus.OK: {"content": {XLSX_MEDIA_TYPE: {}}, "description": "xlsx 文件"}},
    dependencies=[require_perm(ConfigPerm.EXPORT)],
    summary="导出参数配置列表",
)
@oper_log("参数管理", business_type=BusinessType.EXPORT)
async def export_configs(
    query: Annotated[ConfigFilterQuery, Query()],
    service: ConfigServiceDep,
    labels: ConfigLabelsDep,
) -> Response:
    """按列表页的筛选条件导出，筛选项和 `/list` 是同一套，但不收分页。

    导出的是筛选条件命中的全部数据，收下 `current` / `size` 也不会生效，只会让 Swagger 上多出
    两个填了没用的参数。翻页在 `iter_export_pages` 里自己做。

    这是本模块唯一不走 `R` 信封的接口：xlsx 是二进制文件，没有信封可包。所以显式写了
    `response_model=None` 并在 `responses` 里声明 content type，Swagger 上画的和真实返回
    仍然是同一件事。

    一页一页取、一页一页写，整张表不进内存。文件落在磁盘上，发完由响应的后台任务删掉。

    文件里带着每个参数的键值，所以这条卡导出权限，没有跟着 `/configKey` 降到普通登录。
    """
    async with open_workbook(ConfigExportRow, sheet_name="参数数据") as writer:
        async for page in service.iter_export_pages(query.to_criteria()):
            await writer.add([ConfigExportRow.from_view(view, labels) for view in page])
    return xlsx_response(writer.path, "参数数据.xlsx")


# 查询接口不标 @oper_log
@router.get("/configKey/{config_key}", response_model=R[str], summary="根据参数键名查询参数值")
async def get_config_value(
    config_key: Annotated[
        str, Path(min_length=1, max_length=CONFIG_KEY_MAX_LENGTH, description="参数键名")
    ],
    _user: CurrentUserDep,
    service: ConfigServiceDep,
) -> R[str]:
    """按键名取参数值，走缓存。RuoYi 那条没挂任何权限，前端按键名读开关时调它。

    **登录这一层不能省**：租户条件靠当前会话补，不挂的话这个端点回的是所有租户的参数。

    没配过的键名回空串而不是 404，和 RuoYi 一致：调用方多半是 `if 值 == "true"` 这类判断。

    这里不卡键名的命名格式，写入那两个请求体才卡：接管一个已经装了怪键名的库时，那些参数仍然
    读得出来。
    """
    return R.ok(await service.value_of(config_key))


@router.post(
    "",
    response_model=R[ConfigResponse],
    status_code=HTTPStatus.CREATED,
    dependencies=[require_perm(ConfigPerm.ADD)],
    summary="新增参数配置",
)
@oper_log("参数管理", business_type=BusinessType.INSERT)
async def create_config(body: ConfigSaveRequest, service: ConfigServiceDep) -> R[ConfigResponse]:
    view = await service.create(body.to_draft())
    return R.ok(ConfigResponse.from_view(view), msg="新增成功")


@router.put(
    "",
    response_model=R[ConfigResponse],
    dependencies=[require_perm(ConfigPerm.EDIT)],
    summary="修改参数配置",
)
@oper_log("参数管理", business_type=BusinessType.UPDATE)
async def update_config(body: ConfigUpdateRequest, service: ConfigServiceDep) -> R[ConfigResponse]:
    view = await service.update(body.config_id, body.to_draft())
    return R.ok(ConfigResponse.from_view(view), msg="修改成功")


@router.put(
    "/updateByKey",
    response_model=R[ConfigResponse],
    dependencies=[require_perm(ConfigPerm.EDIT)],
    summary="根据参数键名修改参数配置",
)
@oper_log("参数管理", business_type=BusinessType.UPDATE)
async def update_config_by_key(
    body: ConfigValueUpdateRequest, service: ConfigServiceDep
) -> R[ConfigResponse]:
    """只改键值，名称、是否内置和备注都不动，理由见 `ConfigValueUpdateRequest`。"""
    view = await service.update_value(body.config_key, body.config_value)
    return R.ok(ConfigResponse.from_view(view), msg="修改成功")


@router.delete(
    "/refreshCache",
    response_model=R[None],
    # RuoYi 这条卡的就是 remove，不是 edit：清缓存和删参数一样属于"能把线上配置搞没"的操作
    dependencies=[require_perm(ConfigPerm.REMOVE)],
    summary="刷新参数缓存",
)
@oper_log("参数管理", business_type=BusinessType.CLEAN)
async def refresh_config_cache(service: ConfigServiceDep) -> R[None]:
    """清掉本租户的参数缓存。正常路径下用不到，是直接改库之后的兜底开关。"""
    await service.refresh_cache()
    return R.ok(msg="刷新成功")


@router.delete(
    "/{config_ids}",
    response_model=R[None],
    dependencies=[require_perm(ConfigPerm.REMOVE)],
    summary="删除参数配置",
)
@oper_log("参数管理", business_type=BusinessType.DELETE)
async def delete_configs(config_ids: ConfigIdsPath, service: ConfigServiceDep) -> R[None]:
    """删一批参数。有一条不在库里、或者是内置参数，就整批都不删。"""
    await service.delete(parse_config_ids(config_ids))
    return R.ok(msg="删除成功")


# 查询接口不标 @oper_log。声明在最后：前面那些固定路径得先匹配上。
@router.get(
    "/{config_id}",
    response_model=R[ConfigResponse],
    dependencies=[require_perm(ConfigPerm.QUERY)],
    summary="获取参数配置详细信息",
)
async def get_config(
    config_id: Annotated[int, Path(gt=0, description="参数主键")],
    service: ConfigServiceDep,
) -> R[ConfigResponse]:
    return R.ok(ConfigResponse.from_view(await service.get(config_id)))
