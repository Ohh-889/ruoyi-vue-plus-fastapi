"""角色模块的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。异常消息里带着冲突的角色名和标识，
那只进日志；对外文案是固定句子。
"""

from __future__ import annotations

from collections.abc import Sequence
from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class RoleError(Exception):
    """角色模块的业务异常基类。"""


class RoleNotFound(RoleError):
    """角色 id 在库里没有对应的行，或者那一行已经被软删除。"""

    def __init__(self, role_id: int) -> None:
        super().__init__(f"角色不存在：{role_id}")
        self.role_id = role_id


class RoleDataScopeDenied(RoleError):
    """这个角色不在当前账号的数据权限范围内，对应 RuoYi 的"没有权限访问角色数据！"。"""

    def __init__(self, role_id: int) -> None:
        super().__init__(f"角色 {role_id} 不在当前账号的数据权限范围内")
        self.role_id = role_id


class RoleNameDuplicated(RoleError):
    """租户内已经有同名角色了。"""

    def __init__(self, role_name: str) -> None:
        super().__init__(f"角色名称已存在：{role_name}")
        self.role_name = role_name


class RoleKeyDuplicated(RoleError):
    """角色标识被别的角色占了。

    标识是权限判定真正认的东西，两个角色配出同一个标识之后，"这个人有没有 X 权限"会因为命中
    哪一行而给出两种答案。
    """

    def __init__(self, role_key: str) -> None:
        super().__init__(f"角色权限已存在：{role_key}")
        self.role_key = role_key


class SuperAdminRoleProtected(RoleError):
    """有人想动超级管理员角色。改坏它之后没人再进得了后台，所以一律拦掉。"""

    def __init__(self, role_id: int) -> None:
        super().__init__(f"不允许操作超级管理员角色：{role_id}")
        self.role_id = role_id


class SuperAdminRoleNotAssignable(RoleError):
    """有人想把超管角色挂到普通账号上。

    和 `SuperAdminRoleProtected` 分开：那条说的是"不许改这个角色本身"，这条说的是"不许把它
    发出去"。挂上去的账号立刻拿到全部权限，而做这件事只需要"能编辑用户"。
    """

    def __init__(self, role_id: int) -> None:
        super().__init__(f"不允许为普通用户分配超级管理员角色：{role_id}")
        self.role_id = role_id


class BuiltinRoleKeyReserved(RoleError):
    """有人想把角色标识配成系统内置的那两个，或者想改掉内置角色自己的标识。"""

    def __init__(self, role_key: str) -> None:
        super().__init__(f"系统内置管理员角色标识符：{role_key}")
        self.role_key = role_key


class RoleAssignedToUser(RoleError):
    """还有用户挂着这个角色，删不掉。"""

    def __init__(self, role_id: int, role_name: str) -> None:
        super().__init__(f"角色 {role_name}（{role_id}）已分配给用户")
        self.role_id = role_id
        self.role_name = role_name


class RoleDisableRejected(RoleError):
    """还有用户挂着这个角色，不让停用。

    和删除分成两个异常是因为对外文案不一样：操作者点的是"停用"，回一句"不允许删除"会让他
    以为自己点错了按钮。
    """

    def __init__(self, role_id: int, role_name: str) -> None:
        super().__init__(f"角色 {role_name}（{role_id}）下还有已分配的用户")
        self.role_id = role_id
        self.role_name = role_name


class RoleMenuAncestorsMissing(RoleError):
    """提交的菜单授权漏了上级目录。

    漏了之后这个角色的路由表是空的：路由树从 `parent_id == 0` 的菜单开始建，父级不在授权里
    的节点整支不出现，十几个菜单一个都渲染不出来。不拦的话保存成功、界面无提示，要等挂着
    这个角色的人登进去看见空白侧边栏才发现，那时离操作已经很远了。
    """

    def __init__(self, menu_ids: Sequence[int]) -> None:
        super().__init__(f"菜单授权缺少上级目录：{list(menu_ids)}")
        self.menu_ids = tuple(menu_ids)


class SelfRoleChangeRejected(RoleError):
    """有人在给自己加减角色。

    改完他自己的权限就变了，而这次请求是靠改之前的权限放行的。最典型的是管理员把自己从管理员
    角色里摘出去，然后再也进不来。
    """

    def __init__(self, user_id: int) -> None:
        super().__init__(f"不允许修改当前用户的角色：{user_id}")
        self.user_id = user_id


# 由 app/main.py 在启动时登记进全局映射表。
#
# 除了"不存在"，其余都是 409：请求本身合法，是和库里已有的数据、或者和内置角色冲突，把那边的
# 角色改个名、或者先把人从角色上摘下来，同一个请求就能过。
ROLE_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 404：角色 id 在路径上，指向的东西不存在。
    RoleNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "角色不存在"),
    # 403 而不是 404：请求本身没毛病，是这个账号的数据范围够不着这一条。
    RoleDataScopeDenied: ErrorMapping(HTTPStatus.FORBIDDEN, "没有权限访问角色数据"),
    RoleNameDuplicated: ErrorMapping(HTTPStatus.CONFLICT, "角色名称已存在"),
    RoleKeyDuplicated: ErrorMapping(HTTPStatus.CONFLICT, "角色权限已存在"),
    SuperAdminRoleProtected: ErrorMapping(HTTPStatus.CONFLICT, "不允许操作超级管理员角色"),
    # 403 而不是 409：请求本身合法、也不和已有数据冲突，是这个操作者不够格发出这个角色。
    SuperAdminRoleNotAssignable: ErrorMapping(
        HTTPStatus.FORBIDDEN, "不允许为普通用户分配超级管理员角色"
    ),
    BuiltinRoleKeyReserved: ErrorMapping(HTTPStatus.CONFLICT, "不允许使用系统内置管理员角色标识符"),
    # 400 而不是 409：不和任何已有数据冲突，是提交上来的这份授权自己就不完整。
    RoleMenuAncestorsMissing: ErrorMapping(
        HTTPStatus.BAD_REQUEST, "菜单授权缺少上级目录，请连同上级目录一起勾选"
    ),
    RoleAssignedToUser: ErrorMapping(HTTPStatus.CONFLICT, "角色已分配用户，不允许删除"),
    RoleDisableRejected: ErrorMapping(HTTPStatus.CONFLICT, "角色已分配用户，不允许停用"),
    SelfRoleChangeRejected: ErrorMapping(HTTPStatus.CONFLICT, "不允许修改当前用户的角色"),
}
