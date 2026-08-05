"""部门模块挂在用户管理下的 v1 路由。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from app.core.operlog import OperLogRoute
from app.core.response import R
from app.modules.auth.api.deps import SuperAdminDep
from app.modules.dept.api.v1.schemas import DeptTreeQuery, DeptTreeResponse
from app.modules.dept.dependencies import DeptServiceDep

router = APIRouter(prefix="/system/dept", tags=["system-user"], route_class=OperLogRoute)


@router.get(
    "/deptTree",
    response_model=R[list[DeptTreeResponse]],
    response_model_exclude_none=True,
    summary="获取部门树列表",
)
async def dept_tree(
    query: Annotated[DeptTreeQuery, Query()],
    _admin: SuperAdminDep,
    service: DeptServiceDep,
) -> R[list[DeptTreeResponse]]:
    """查询当前租户的部门下拉树；权限点模块接入前由超级管理员门禁代管。"""
    nodes = await service.tree(query.to_criteria())
    return R.ok([DeptTreeResponse.from_node(node) for node in nodes])
