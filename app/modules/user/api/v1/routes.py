"""用户管理 v1 路由。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from app.core.operlog import OperLogRoute
from app.core.pagination import Page
from app.core.response import R
from app.modules.auth.api.deps import SuperAdminDep
from app.modules.user.api.v1.schemas import UserListQuery, UserListResponse
from app.modules.user.dependencies import UserServiceDep

router = APIRouter(prefix="/system/user", tags=["system-user"], route_class=OperLogRoute)


# 查询接口不标 @oper_log
@router.get("/list", response_model=R[Page[UserListResponse]], summary="获取用户列表")
async def list_users(
    query: Annotated[UserListQuery, Query()],
    _admin: SuperAdminDep,
    service: UserServiceDep,
) -> R[Page[UserListResponse]]:
    """查询当前租户的用户；权限点模块接入前由超级管理员门禁代管。"""
    result = await service.list_users(query.to_filter())
    return R.ok(Page.from_result(result.map(UserListResponse.from_item), query=query))
