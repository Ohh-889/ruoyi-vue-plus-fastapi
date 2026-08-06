"""给一批用户补上他挂着的角色和岗位。

响应里的 `user` 要带角色和岗位的名字，而那两张目录表分别属于 role 和 post 上下文，本模块只
有关联表。三条用例的结果在这里拼起来：user 给关联 id，role 和 post 各给自己的视图。

拼装放接口层而不是 `UserService`：role 和 post 装配自己的 service 时都要用 `UserService`，
本模块的用例再去 import 它们就成环了。接口层没有这个约束，模块内的 `api/` 只有自己的路由
import，这条边到此为止。

批量取而不是逐行去问：列表一页几十个人，逐行查会是几十次往返。四条查询封顶，和人数无关。

不放 `api/v1/` 下：它不是对外契约，出 v2 时不会有第二份。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from app.modules.post.service import PostService, PostView
from app.modules.role.service import RoleService, RoleView
from app.modules.user.listing import UserListItem
from app.modules.user.service import UserService


@dataclass(frozen=True, slots=True)
class UserBinding:
    """一个人挂着的角色和岗位，id 和名字都有。"""

    role_ids: list[int] = field(default_factory=list)
    post_ids: list[int] = field(default_factory=list)
    roles: list[RoleView] = field(default_factory=list)
    posts: list[PostView] = field(default_factory=list)


class UserBindingLoader:
    """按人取角色和岗位。一次装一批，别在循环里调。"""

    def __init__(self, users: UserService, roles: RoleService, posts: PostService) -> None:
        self._users = users
        self._roles = roles
        self._posts = posts

    async def load(self, items: Sequence[UserListItem]) -> dict[int, UserBinding]:
        """这批人各自挂着什么，按用户 id 索引。"""
        bindings = await self._users.bindings_of([item.id for item in items])
        roles = {
            view.id: view
            for view in await self._roles.views_of(
                {role_id for binding in bindings.values() for role_id in binding.role_ids}
            )
        }
        posts = {
            view.id: view
            for view in await self._posts.views_of(
                {post_id for binding in bindings.values() for post_id in binding.post_ids}
            )
        }

        return {
            user_id: UserBinding(
                role_ids=binding.role_ids,
                post_ids=binding.post_ids,
                # 目录里查不到的 id 直接跳过：角色或岗位被删了，关联行还在
                roles=[roles[role_id] for role_id in binding.role_ids if role_id in roles],
                posts=[posts[post_id] for post_id in binding.post_ids if post_id in posts],
            )
            for user_id, binding in bindings.items()
        }

    async def of(self, item: UserListItem) -> UserBinding:
        """单个人的那份。新增、修改、详情这些一次只回一个人的接口用它。"""
        return (await self.load([item])).get(item.id, UserBinding())
