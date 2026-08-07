"""装配：把 service 需要的东西接上。全模块唯一一处。

接的是部门和用户模块的用例入口，不是它们的仓储。部门那边只用查询（部门名、归属部门的子树），
所以 import 的是 `DeptServiceDep` 而不是写用例。

反过来"部门下还有没有岗位"那条判断不在这里，在 `occupancy.py`：部门模块要用它，从这里拿就
成环了。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.dept.dependencies import DeptServiceDep
from app.modules.dict.api.deps import DictDataServiceDep
from app.modules.post.api.labels import PostLabels, load_post_labels
from app.modules.post.repository import PostRepository
from app.modules.post.service import PostService
from app.modules.user.dependencies import UserServiceDep


def get_post_service(
    session: SessionDep, depts: DeptServiceDep, users: UserServiceDep
) -> PostService:
    # service 和仓储共用这一个会话对象，事务边界因此落在用例上
    return PostService(session, PostRepository(session), depts, users)


PostServiceDep = Annotated[PostService, Depends(get_post_service)]


async def get_post_labels(dicts: DictDataServiceDep) -> PostLabels:
    return await load_post_labels(dicts)


PostLabelsDep = Annotated[PostLabels, Depends(get_post_labels)]
