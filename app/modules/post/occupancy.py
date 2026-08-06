"""岗位模块对外的第二个入口：某个部门下还有没有岗位。

单独一个文件，没有并进 `service.py` + `api/deps.py`：装配 `PostService` 要用到部门模块（列表
要显示部门名、按归属部门筛选），部门模块装配自己的写用例又要用到这条判断，两边的装配互相
import 会成环。这个文件只碰 sys_post 一张表，谁都能 import。

部门模块认的是它自己 `ports.py` 里的 Protocol，这里不继承任何东西。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.post.repository import PostRepository


class PostDeptOccupancy:
    """部门下有没有岗位。"""

    def __init__(self, repository: PostRepository) -> None:
        self._repository = repository

    async def exists_in_dept(self, dept_id: int) -> bool:
        return await self._repository.exists_in_dept(dept_id)


def get_post_dept_occupancy(session: SessionDep) -> PostDeptOccupancy:
    return PostDeptOccupancy(PostRepository(session))


PostDeptOccupancyDep = Annotated[PostDeptOccupancy, Depends(get_post_dept_occupancy)]
