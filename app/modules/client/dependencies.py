"""装配：把 service 需要的东西接上。全模块唯一一处。"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.client.repository import ClientRepository
from app.modules.client.service import ClientService


def get_client_repository(session: SessionDep) -> ClientRepository:
    return ClientRepository(session)


def get_client_service(
    repository: Annotated[ClientRepository, Depends(get_client_repository)],
) -> ClientService:
    return ClientService(repository)


ClientServiceDep = Annotated[ClientService, Depends(get_client_service)]
