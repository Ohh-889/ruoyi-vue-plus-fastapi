"""装配：把 service 需要的东西接上。全模块唯一一处。"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.dept.repository import DeptRepository
from app.modules.dept.service import DeptService


def get_dept_service(session: SessionDep) -> DeptService:
    return DeptService(DeptRepository(session))


DeptServiceDep = Annotated[DeptService, Depends(get_dept_service)]
