"""装配：把 service 需要的东西接上。全模块唯一一处。

接的是用户模块的用例入口，不是它的仓储：列表要把审计列上的 create_by 显示成账号名，按创建人
筛选又要反过来把账号名换成 id，`sys_user` 在那边。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.notice.repository import NoticeRepository
from app.modules.notice.service import NoticeService
from app.modules.user.dependencies import UserServiceDep


def get_notice_service(session: SessionDep, users: UserServiceDep) -> NoticeService:
    # service 和仓储共用这一个会话对象，事务边界因此落在用例上
    return NoticeService(session, NoticeRepository(session), users)


NoticeServiceDep = Annotated[NoticeService, Depends(get_notice_service)]
