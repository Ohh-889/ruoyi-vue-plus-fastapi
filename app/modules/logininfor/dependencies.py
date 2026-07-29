"""装配：把 service 需要的东西接上。全模块唯一一处。"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.logininfor.repository import LoginInfoRepository
from app.modules.logininfor.service import LoginInfoService


def get_login_info_service(session: SessionDep) -> LoginInfoService:
    # service 和仓储共用这一个会话对象，日志那次单独 commit 才提交得到同一批数据
    return LoginInfoService(session, LoginInfoRepository(session))


LoginInfoServiceDep = Annotated[LoginInfoService, Depends(get_login_info_service)]
