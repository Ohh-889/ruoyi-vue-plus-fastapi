"""装配：把两个 service 需要的东西接上。全模块唯一一处。

装配放在模块根上而不是 `api/deps.py`：auth 模块要拿 `ClientServiceDep`，而跨模块 import 对方的
`api/` 是不允许的。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.client.api.labels import ClientLabels, load_client_labels
from app.modules.client.repository import ClientRepository
from app.modules.client.service import ClientAdminService, ClientService
from app.modules.dict.api.deps import DictDataServiceDep


def get_client_service(session: SessionDep) -> ClientService:
    return ClientService(ClientRepository(session))


ClientServiceDep = Annotated[ClientService, Depends(get_client_service)]


def get_client_admin_service(session: SessionDep) -> ClientAdminService:
    # service 和仓储共用这一个会话对象，事务边界因此落在用例上
    return ClientAdminService(session, ClientRepository(session))


ClientAdminServiceDep = Annotated[ClientAdminService, Depends(get_client_admin_service)]


async def get_client_labels(dicts: DictDataServiceDep) -> ClientLabels:
    return await load_client_labels(dicts)


ClientLabelsDep = Annotated[ClientLabels, Depends(get_client_labels)]
