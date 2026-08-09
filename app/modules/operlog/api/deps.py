"""装配：把 service 需要的东西接上。全模块唯一一处。

用例本身不接别的模块：操作人、部门名、归属地都是写日志那一刻算好存进行里的，查的时候不再
回头问 user 模块。日志要能说明"当时"发生了什么，人事后改了昵称、换了部门都不该改写历史。

导出的文案是唯一的例外，它要去问 dict 模块，见 `labels.py`。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.dict.dependencies import DictDataServiceDep
from app.modules.operlog.api.labels import OperLogLabels, load_oper_log_labels
from app.modules.operlog.repository import OperLogRepository
from app.modules.operlog.service import OperLogService


def get_oper_log_service(session: SessionDep) -> OperLogService:
    # service 和仓储共用这一个会话对象，事务边界因此落在用例上
    return OperLogService(session, OperLogRepository(session))


OperLogServiceDep = Annotated[OperLogService, Depends(get_oper_log_service)]


async def get_oper_log_labels(dicts: DictDataServiceDep) -> OperLogLabels:
    return await load_oper_log_labels(dicts)


OperLogLabelsDep = Annotated[OperLogLabels, Depends(get_oper_log_labels)]
