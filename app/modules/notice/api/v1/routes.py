"""通知公告管理 v1 路由。

`/list` 声明在 `/{notice_id}` 前面。FastAPI 按声明顺序匹配，反过来的话 `list` 会被当成公告 id
传进去，然后一律 422。
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.core.operlog import BusinessType, OperLogRoute, oper_log
from app.core.pagination import Page
from app.core.response import R
from app.modules.auth.dependencies import require_perm
from app.modules.notice.api.deps import NoticeServiceDep
from app.modules.notice.api.v1.schemas import (
    NoticeListQuery,
    NoticeResponse,
    NoticeSaveRequest,
    NoticeUpdateRequest,
)
from app.modules.notice.constants import NoticePerm

router = APIRouter(prefix="/system/notice", tags=["system-notice"], route_class=OperLogRoute)

# 逗号分隔的一串公告 id。格式不对由 FastAPI 直接回 422，不用等到端点里 int() 抛出来变成 500。
NoticeIdsPath = Annotated[str, Path(pattern=r"^\d+(,\d+)*$", description="逗号分隔的公告ID")]


def parse_notice_ids(raw: str) -> list[int]:
    """把路径上的 `1,2,3` 解析成 id 列表。格式由上面那个正则先卡过一道。"""
    return [int(part) for part in raw.split(",")]


# 查询接口不标 @oper_log
@router.get(
    "/list",
    response_model=R[Page[NoticeResponse]],
    dependencies=[require_perm(NoticePerm.LIST)],
    summary="获取通知公告列表",
)
async def list_notices(
    query: Annotated[NoticeListQuery, Query()],
    service: NoticeServiceDep,
) -> R[Page[NoticeResponse]]:
    """查询当前租户的公告。"""
    result = await service.list_notices(query.to_criteria(), query.to_window())
    return R.ok(Page.from_result(result.map(NoticeResponse.from_view), query=query))


@router.post(
    "",
    response_model=R[NoticeResponse],
    status_code=HTTPStatus.CREATED,
    dependencies=[require_perm(NoticePerm.ADD)],
    summary="新增通知公告",
)
@oper_log("通知公告", business_type=BusinessType.INSERT)
async def create_notice(body: NoticeSaveRequest, service: NoticeServiceDep) -> R[NoticeResponse]:
    view = await service.create(body.to_draft())
    return R.ok(NoticeResponse.from_view(view), msg="新增成功")


@router.put(
    "",
    response_model=R[NoticeResponse],
    dependencies=[require_perm(NoticePerm.EDIT)],
    summary="修改通知公告",
)
@oper_log("通知公告", business_type=BusinessType.UPDATE)
async def update_notice(body: NoticeUpdateRequest, service: NoticeServiceDep) -> R[NoticeResponse]:
    view = await service.update(body.notice_id, body.to_draft())
    return R.ok(NoticeResponse.from_view(view), msg="修改成功")


@router.delete(
    "/{notice_ids}",
    response_model=R[None],
    dependencies=[require_perm(NoticePerm.REMOVE)],
    summary="删除通知公告",
)
@oper_log("通知公告", business_type=BusinessType.DELETE)
async def delete_notices(notice_ids: NoticeIdsPath, service: NoticeServiceDep) -> R[None]:
    """删一批公告。有一条不在库里就整批都不删。"""
    await service.delete(parse_notice_ids(notice_ids))
    return R.ok(msg="删除成功")


# 查询接口不标 @oper_log。声明在最后：前面那条固定路径得先匹配上。
@router.get(
    "/{notice_id}",
    response_model=R[NoticeResponse],
    dependencies=[require_perm(NoticePerm.QUERY)],
    summary="获取通知公告详细信息",
)
async def get_notice(
    notice_id: Annotated[int, Path(gt=0, description="公告ID")],
    service: NoticeServiceDep,
) -> R[NoticeResponse]:
    return R.ok(NoticeResponse.from_view(await service.get(notice_id)))
