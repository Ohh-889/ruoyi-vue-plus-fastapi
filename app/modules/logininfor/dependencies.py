"""装配：把 service 需要的东西接上。全模块唯一一处。

装配放在模块根上而不是 `api/deps.py`：auth 模块要拿 `LoginInfoServiceDep` 往这里写日志，
而跨模块 import 对方的 `api/` 是不允许的。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.dict.api.deps import DictDataServiceDep
from app.modules.logininfor.api.labels import LoginInfoLabels, load_login_info_labels
from app.modules.logininfor.repository import LoginInfoRepository
from app.modules.logininfor.service import LoginInfoService


def get_login_info_service(session: SessionDep) -> LoginInfoService:
    # service 和仓储共用这一个会话对象，日志那次单独 commit 才提交得到同一批数据
    return LoginInfoService(session, LoginInfoRepository(session))


LoginInfoServiceDep = Annotated[LoginInfoService, Depends(get_login_info_service)]


async def get_login_info_labels(dicts: DictDataServiceDep) -> LoginInfoLabels:
    return await load_login_info_labels(dicts)


LoginInfoLabelsDep = Annotated[LoginInfoLabels, Depends(get_login_info_labels)]
