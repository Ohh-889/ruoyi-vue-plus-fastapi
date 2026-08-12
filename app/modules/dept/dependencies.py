"""装配：把 service 需要的东西接上。全模块唯一一处。

三条跨模块的线都在这里接：负责人 id 显示成名字要 user，停用和删除前"部门下还有没有东西"要
user 和 post。接的是它们各自那个只碰自己表的窄入口（`directory.py` / `occupancy.py`），不是
整个 UserService / PostService：那两个 service 自己就依赖部门查询，接过来对象图直接成环。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import RedisDep, SessionDep
from app.modules.dept.repository import DeptRepository
from app.modules.dept.service import DeptAdminService, DeptService
from app.modules.post.occupancy import PostDeptOccupancyDep
from app.modules.user.directory import UserDirectoryDep
from app.modules.user.occupancy import UserDeptOccupancyDep


def get_dept_service(session: SessionDep, users: UserDirectoryDep) -> DeptService:
    return DeptService(DeptRepository(session), users)


DeptServiceDep = Annotated[DeptService, Depends(get_dept_service)]


def get_dept_admin_service(
    session: SessionDep,
    queries: DeptServiceDep,
    users: UserDeptOccupancyDep,
    posts: PostDeptOccupancyDep,
    redis: RedisDep,
) -> DeptAdminService:
    # service 和仓储共用这一个会话对象，事务边界因此落在用例上
    # redis 只用来清部门子树缓存：改完树不清，数据权限会按旧的树算，最长错 30 天
    return DeptAdminService(session, DeptRepository(session), queries, users, posts, redis)


DeptAdminServiceDep = Annotated[DeptAdminService, Depends(get_dept_admin_service)]
