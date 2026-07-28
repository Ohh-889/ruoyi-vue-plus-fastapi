"""装配：把 service 需要的东西接上。全模块唯一一处。

测试里换实现走这里：

    app.dependency_overrides[get_user_service] = lambda: FakeUserService()
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.user.repository import UserRepository
from app.modules.user.service import UserService


def get_user_repository(session: SessionDep) -> UserRepository:
    return UserRepository(session)


def get_user_service(
    session: SessionDep,
    repository: Annotated[UserRepository, Depends(get_user_repository)],
) -> UserService:
    # 两处拿到的是同一个会话对象，Depends 在一次请求内会缓存结果
    return UserService(session, repository)


UserServiceDep = Annotated[UserService, Depends(get_user_service)]
