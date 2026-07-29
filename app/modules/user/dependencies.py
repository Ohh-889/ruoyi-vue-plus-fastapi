"""装配：把 service 需要的东西接上。全模块唯一一处。

测试里换实现走这里：

    app.dependency_overrides[get_user_service] = lambda: FakeUserService()
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.dept.dependencies import DeptServiceDep
from app.modules.user.repository import UserRepository
from app.modules.user.service import UserService


def get_user_service(session: SessionDep, depts: DeptServiceDep) -> UserService:
    # service 和仓储共用这一个会话对象，事务边界因此落在用例上
    return UserService(session, UserRepository(session), depts)


UserServiceDep = Annotated[UserService, Depends(get_user_service)]
