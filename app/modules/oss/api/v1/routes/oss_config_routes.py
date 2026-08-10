"""对象存储配置 v1 路由。

**这几个接口管的是 AccessKey 和 SecretKey**，权限点和文件那几个是分开的
（`system:ossConfig:*`），别为了省事把两组一起发给同一个角色。

固定路径 `/list`、`/changeStatus` 都声明在 `/{oss_config_id}` 和 `/{oss_config_ids}` 前面。
FastAPI 按声明顺序匹配，反过来的话 `changeStatus` 会被当成一串 id 传进去，然后一律 422。
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.core.operlog import BusinessType, OperLogRoute, oper_log
from app.core.pagination import Page
from app.core.response import R
from app.modules.auth.dependencies import require_perm
from app.modules.oss.api.deps import OssConfigServiceDep
from app.modules.oss.api.v1.schemas import (
    OssConfigListQuery,
    OssConfigResponse,
    OssConfigSaveRequest,
    OssConfigStatusRequest,
    OssConfigUpdateRequest,
)
from app.modules.oss.constants import OssConfigPerm

router = APIRouter(
    prefix="/resource/oss/config", tags=["resource-oss-config"], route_class=OperLogRoute
)

# 逗号分隔的一串配置 id。格式不对由 FastAPI 直接回 422。
OssConfigIdsPath = Annotated[str, Path(pattern=r"^\d+(,\d+)*$", description="逗号分隔的配置主键")]


def parse_config_ids(raw: str) -> list[int]:
    """把路径上的 `1,2,3` 解析成 id 列表。格式由上面那个正则先卡过一道。"""
    return [int(part) for part in raw.split(",")]


# 查询接口不标 @oper_log
@router.get(
    "/list",
    response_model=R[Page[OssConfigResponse]],
    dependencies=[require_perm(OssConfigPerm.LIST)],
    summary="查询对象存储配置列表",
)
async def list_configs(
    query: Annotated[OssConfigListQuery, Query()],
    service: OssConfigServiceDep,
) -> R[Page[OssConfigResponse]]:
    result = await service.list_configs(query.to_criteria(), query.to_window())
    return R.ok(Page.from_result(result.map(OssConfigResponse.from_view), query=query))


@router.post(
    "",
    response_model=R[OssConfigResponse],
    status_code=HTTPStatus.CREATED,
    dependencies=[require_perm(OssConfigPerm.ADD)],
    summary="新增对象存储配置",
)
@oper_log("对象存储配置", business_type=BusinessType.INSERT, exclude_params=["secretKey"])
async def create_config(
    body: OssConfigSaveRequest, service: OssConfigServiceDep
) -> R[OssConfigResponse]:
    """新增一套存储配置。标成默认的话，原来那条默认自动让位。

    `secretKey` 从操作日志里排掉：脱敏是按子串匹配的，`secretKey` 里带 `secret` 正好命中，
    显式写出来是为了别人改字段名时能看见这条约束。
    """
    view = await service.create(body.to_draft())
    return R.ok(OssConfigResponse.from_view(view), msg="新增成功")


@router.put(
    "",
    response_model=R[OssConfigResponse],
    dependencies=[require_perm(OssConfigPerm.EDIT)],
    summary="修改对象存储配置",
)
@oper_log("对象存储配置", business_type=BusinessType.UPDATE, exclude_params=["secretKey"])
async def update_config(
    body: OssConfigUpdateRequest, service: OssConfigServiceDep
) -> R[OssConfigResponse]:
    """整条覆盖，密钥要重填一遍，理由见 `OssConfigUpdateRequest`。"""
    view = await service.update(body.oss_config_id, body.to_draft())
    return R.ok(OssConfigResponse.from_view(view), msg="修改成功")


@router.put(
    "/changeStatus",
    response_model=R[OssConfigResponse],
    dependencies=[require_perm(OssConfigPerm.EDIT)],
    summary="切换默认存储配置",
)
@oper_log("对象存储状态修改", business_type=BusinessType.UPDATE)
async def change_config_status(
    body: OssConfigStatusRequest, service: OssConfigServiceDep
) -> R[OssConfigResponse]:
    """把一条配置设为默认（`status=0`）或取消默认。设为默认时原来那条自动让位。"""
    view = await service.change_status(body.oss_config_id, body.status)
    return R.ok(OssConfigResponse.from_view(view), msg="修改成功")


@router.delete(
    "/{oss_config_ids}",
    response_model=R[None],
    dependencies=[require_perm(OssConfigPerm.REMOVE)],
    summary="删除对象存储配置",
)
@oper_log("对象存储配置", business_type=BusinessType.DELETE)
async def delete_configs(oss_config_ids: OssConfigIdsPath, service: OssConfigServiceDep) -> R[None]:
    """删一批配置。内置的那四条删不掉，历史文件还指着它们。"""
    await service.delete(parse_config_ids(oss_config_ids))
    return R.ok(msg="删除成功")


# 查询接口不标 @oper_log。声明在最后：前面那些固定路径得先匹配上。
@router.get(
    "/{oss_config_id}",
    response_model=R[OssConfigResponse],
    dependencies=[require_perm(OssConfigPerm.LIST)],
    summary="获取对象存储配置详细信息",
)
async def get_config(
    oss_config_id: Annotated[int, Path(gt=0, description="配置主键")],
    service: OssConfigServiceDep,
) -> R[OssConfigResponse]:
    return R.ok(OssConfigResponse.from_view(await service.get(oss_config_id)))
