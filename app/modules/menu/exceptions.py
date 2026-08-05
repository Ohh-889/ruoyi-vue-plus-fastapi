"""菜单模块的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。异常消息里带着冲突的菜单名，那只
进日志；对外文案是固定句子。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class MenuError(Exception):
    """菜单模块的业务异常基类。"""


class MenuNotFound(MenuError):
    """菜单 id 在库里没有对应的行。"""

    def __init__(self, menu_id: int) -> None:
        super().__init__(f"菜单不存在：{menu_id}")
        self.menu_id = menu_id


class MenuNameDuplicated(MenuError):
    """同一个父菜单下已经有同名菜单了。"""

    def __init__(self, menu_name: str, parent_id: int) -> None:
        super().__init__(f"父菜单 {parent_id} 下已存在菜单：{menu_name}")
        self.menu_name = menu_name
        self.parent_id = parent_id


class MenuRouteDuplicated(MenuError):
    """路由地址或路由名称和别的菜单撞了。

    撞了的后果在前端：两条 name 相同的路由，注册在后的那条会把先注册的顶掉，点进去打开的
    是另一个页面，而后端一切正常。
    """

    def __init__(self, route: str, conflict: str) -> None:
        super().__init__(f"路由 {route} 已被菜单占用：{conflict}")
        self.route = route
        self.conflict = conflict


class ExternalMenuNeedsUrl(MenuError):
    """标成外链，但地址不是 http(s) 开头。"""

    def __init__(self, path: str) -> None:
        super().__init__(f"外链地址必须以 http(s):// 开头：{path}")
        self.path = path


class MenuParentIsSelf(MenuError):
    """把菜单挂到了自己身上。成环之后组树会漏掉一整支，前端和后端都不报错。"""

    def __init__(self, menu_id: int) -> None:
        super().__init__(f"菜单 {menu_id} 不能把自己当上级")
        self.menu_id = menu_id


class MenuHasChildren(MenuError):
    """还有子菜单挂在下面，删掉这一条会让子菜单变成孤儿。"""

    def __init__(self, menu_id: int) -> None:
        super().__init__(f"菜单 {menu_id} 下还有子菜单")
        self.menu_id = menu_id


class MenuAssignedToRole(MenuError):
    """还有角色绑着这个菜单。"""

    def __init__(self, menu_id: int) -> None:
        super().__init__(f"菜单 {menu_id} 已分配给角色")
        self.menu_id = menu_id


# 由 app/main.py 在启动时登记进全局映射表。
#
# 除了"不存在"和"外链地址不对"，其余都是 409：请求本身合法，是和库里已有的菜单冲突，
# 改掉那边的数据之后同一个请求就能过。
MENU_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    MenuNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "菜单不存在"),
    # 400：地址的格式不对，是这次提交的内容有问题，跟库里有什么无关。
    ExternalMenuNeedsUrl: ErrorMapping(
        HTTPStatus.BAD_REQUEST, "外链地址必须是完整的 http 或 https 网址"
    ),
    MenuNameDuplicated: ErrorMapping(HTTPStatus.CONFLICT, "同级下已存在同名菜单"),
    # 文案不点名是哪条菜单占用了：路由冲突要看的是完整上下文，让操作者去菜单列表里搜，
    # 比在弹窗里塞一个名字有用。名字在日志里。
    MenuRouteDuplicated: ErrorMapping(HTTPStatus.CONFLICT, "路由地址或路由名称已被占用"),
    MenuParentIsSelf: ErrorMapping(HTTPStatus.CONFLICT, "上级菜单不能选择自己"),
    MenuHasChildren: ErrorMapping(HTTPStatus.CONFLICT, "存在子菜单，不允许删除"),
    MenuAssignedToRole: ErrorMapping(HTTPStatus.CONFLICT, "菜单已分配给角色，不允许删除"),
}
