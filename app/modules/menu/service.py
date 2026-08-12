"""菜单模块的用例入口。外部模块只调这里的方法，不碰 models.py 和 repository.py。

三件事：查（列表、下拉树、前端路由表）、改（增删改和它们的重名/冲突校验）、以及把角色和
租户套餐的授权翻译成"树上该勾哪几个"。

组树和路由翻译的规则在 `tree.py`，那一层不碰数据库。这里只负责取数、按顺序调用、划事务。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.menu.constants import (
    ALL_PERMISSIONS,
    ROOT_MENU_ID,
    TENANT_MANAGEMENT_MENU_ID,
    CacheMode,
    FrameMode,
    MenuType,
    MenuVisibility,
)
from app.modules.menu.exceptions import (
    ExternalMenuNeedsUrl,
    MenuAssignedToRole,
    MenuHasChildren,
    MenuNameDuplicated,
    MenuNotFound,
    MenuParentIsSelf,
    MenuRouteDuplicated,
)
from app.modules.menu.listing import MenuCriteria
from app.modules.menu.models import Menu, is_http_url
from app.modules.menu.repository import MenuRepository
from app.modules.menu.tree import (
    MenuTreeNode,
    RouterView,
    build_forest,
    build_routers,
    build_tree_select,
)
from app.modules.role.service import RoleService
from app.modules.tenant.service import TenantService
from app.shared.enums import Status


@dataclass(frozen=True, slots=True)
class MenuDraft:
    """新增和修改共用的入参。默认值和建表时的默认值一致。"""

    menu_name: str
    menu_type: MenuType
    order_num: int
    parent_id: int = ROOT_MENU_ID
    path: str = ""
    component: str | None = None
    query_param: str | None = None
    is_frame: FrameMode = FrameMode.INTERNAL
    is_cache: CacheMode = CacheMode.CACHED
    visible: MenuVisibility = MenuVisibility.VISIBLE
    status: Status = Status.NORMAL
    perms: str | None = None
    icon: str = "#"
    remark: str = ""


@dataclass(frozen=True, slots=True)
class MenuView:
    """一条菜单的对外视图。"""

    id: int
    menu_name: str
    parent_id: int
    order_num: int
    path: str
    component: str | None
    query_param: str | None
    is_frame: int
    is_cache: int
    menu_type: str
    visible: str
    status: str
    perms: str | None
    icon: str
    remark: str
    create_dept: int | None
    created_at: datetime | None


@dataclass(frozen=True, slots=True)
class MenuTreeSelection:
    """菜单树加上"哪几个该勾中"。分配角色权限、配租户套餐都要这两样一起给。"""

    checked_keys: list[int]
    menus: list[MenuTreeNode]


def _apply(menu: Menu, draft: MenuDraft) -> Menu:
    """把入参写到菜单行上。新增和修改共用，漏字段的话两边会各漏各的。"""
    menu.parent_id = draft.parent_id
    menu.menu_name = draft.menu_name
    menu.order_num = draft.order_num
    menu.path = draft.path
    menu.component = draft.component
    menu.query_param = draft.query_param
    menu.is_frame = draft.is_frame
    menu.is_cache = draft.is_cache
    menu.menu_type = draft.menu_type
    menu.visible = draft.visible
    menu.status = draft.status
    menu.perms = draft.perms
    menu.icon = draft.icon
    menu.remark = draft.remark
    return menu


def _view(menu: Menu) -> MenuView:
    return MenuView(
        id=menu.id,
        menu_name=menu.menu_name,
        parent_id=menu.parent_id,
        order_num=menu.order_num,
        path=menu.path,
        component=menu.component,
        query_param=menu.query_param,
        is_frame=menu.is_frame,
        is_cache=menu.is_cache,
        menu_type=menu.menu_type,
        visible=menu.visible,
        status=menu.status,
        perms=menu.perms,
        icon=menu.icon,
        remark=menu.remark,
        create_dept=menu.create_dept,
        created_at=menu.created_at,
    )


class MenuService:
    def __init__(
        self,
        session: AsyncSession,
        repository: MenuRepository,
        roles: RoleService,
        tenants: TenantService,
    ) -> None:
        self._session = session
        self._repository = repository
        self._roles = roles
        self._tenants = tenants

    async def _granted_menu_ids(self, user_id: int, *, unrestricted: bool) -> list[int] | None:
        """这个人够得着哪些菜单，返回 None 表示不限制。

        `unrestricted` 是超管：他不挂角色也要看得到全部菜单，否则装完系统没人进得去。其余
        人按 `sys_role_menu` 的授权算，停用的角色不算数（由 `menu_ids_of_user` 保证）。
        """
        return None if unrestricted else await self._roles.menu_ids_of_user(user_id)

    async def routers_of(self, user_id: int, *, unrestricted: bool) -> list[RouterView]:
        """这个人登录后能看到的前端路由表。

        一条菜单都没授权就是一张空路由表。
        """
        menu_ids = await self._granted_menu_ids(user_id, unrestricted=unrestricted)
        menus = await self._repository.find_routable(menu_ids=menu_ids)
        return build_routers(build_forest(menus))

    async def perms_of(self, user_id: int, *, unrestricted: bool) -> list[str]:
        """这个人手里有哪些权限标识，前端按钮级的显隐按它算。

        `unrestricted` 是超管，直接给通配符：他不挂角色也该有全部权限，按角色算的话装完系统
        第一个人进去满屏按钮都是灰的。
        """
        if unrestricted:
            return [ALL_PERMISSIONS]
        return await self._repository.find_perms(await self._roles.menu_ids_of_user(user_id))

    async def list_menus(
        self, criteria: MenuCriteria, *, user_id: int, unrestricted: bool
    ) -> list[MenuView]:
        """按条件查菜单，平铺返回。前端按 parentId 自己组树。

        管理端这几条查询和路由表一样按调用者的授权裁剪：租户管理员也进得来，不裁的话他看得
        见全平台的菜单配置，还能拿到自己用不上的权限标识。
        """
        menu_ids = await self._granted_menu_ids(user_id, unrestricted=unrestricted)
        menus = await self._repository.find_all(criteria, menu_ids=menu_ids)
        return [_view(menu) for menu in menus]

    async def tree_select(
        self, criteria: MenuCriteria, *, user_id: int, unrestricted: bool
    ) -> list[MenuTreeNode]:
        """菜单下拉树，同样按调用者的授权裁剪。"""
        menu_ids = await self._granted_menu_ids(user_id, unrestricted=unrestricted)
        return build_tree_select(await self._repository.find_all(criteria, menu_ids=menu_ids))

    async def get(self, menu_id: int) -> MenuView:
        """按 id 取一条菜单，没有就抛 `MenuNotFound`。"""
        return _view(await self._require(menu_id))

    async def role_menu_tree(
        self, role_id: int, *, user_id: int, unrestricted: bool
    ) -> MenuTreeSelection:
        """分配角色菜单权限的界面要的两样：菜单树 + 这个角色已经勾中的节点。

        树按调用者的授权裁剪，勾中的节点不裁：那是这个角色现在的授权事实。少回一个的话界面
        上显示成没勾，租管一保存就把它连带撤掉了。
        """
        selection = await self._roles.menu_selection(role_id)
        checked = await self._repository.find_checked_ids(
            selection.menu_ids, leaf_only=selection.check_strictly
        )
        menus = await self.tree_select(MenuCriteria(), user_id=user_id, unrestricted=unrestricted)
        return MenuTreeSelection(checked_keys=checked, menus=menus)

    async def package_menu_tree(self, package_id: int) -> MenuTreeSelection:
        """配租户套餐的界面要的两样。套餐 id 传 0 表示还没保存过的新套餐，只要树。

        树里去掉租户管理那一支：套餐是用来限定租户能用什么的，把它放进去等于让租户自己
        能改自己的套餐。

        这棵树不按调用者裁剪，和另外几条查询不一样：接口只有超管进得来，而套餐圈的是"这家
        租户能用什么"，跟配置的人自己被授权了什么无关。
        """
        checked: list[int] = []
        if package_id > 0:
            selection = await self._tenants.package_menu_selection(package_id)
            checked = await self._repository.find_checked_ids(
                selection.menu_ids, leaf_only=selection.check_strictly
            )

        menus = [
            node
            for node in build_tree_select(await self._repository.find_all(MenuCriteria()))
            if node.id != TENANT_MANAGEMENT_MENU_ID
        ]
        return MenuTreeSelection(checked_keys=checked, menus=menus)

    async def create(self, draft: MenuDraft) -> MenuView:
        """新增菜单。一次调用一个事务。"""
        menu = _apply(Menu(), draft)
        await self._ensure_can_save(menu, menu_id=None)

        await self._repository.add(menu)
        await self._session.commit()
        # 回读一次才有 created_at：它是数据库的 CURRENT_TIMESTAMP，MySQL 又不支持
        # INSERT ... RETURNING，写完这一列在实例上仍是空的。不显式取，读它的时候会触发
        # 一次惰性加载，异步下直接抛 MissingGreenlet —— 而那时行已经提交了，客户端看到
        # 500 但菜单其实建成功了。sqlite 有 RETURNING，所以这个坑只在 MySQL 上出现。
        await self._session.refresh(menu)
        return _view(menu)

    async def update(self, menu_id: int, draft: MenuDraft) -> MenuView:
        """修改菜单。一次调用一个事务。

        先拿一份没进会话的副本去校验，过了再写回那一行：直接改实体的话，校验语句触发的
        autoflush 会先把改动刷进库，重名判定看到的就是改完之后的样子。
        """
        menu = await self._require(menu_id)
        if draft.parent_id == menu_id:
            raise MenuParentIsSelf(menu_id)
        await self._ensure_can_save(_apply(Menu(), draft), menu_id=menu_id)

        _apply(menu, draft)
        await self._session.commit()
        return _view(menu)

    async def delete(self, menu_id: int) -> None:
        """删一条菜单。下面还挂着子菜单、或者还有角色绑着它，都不让删。"""
        await self._require(menu_id)
        blocked = await self._repository.find_blocked_parent([menu_id])
        if blocked is not None:
            raise MenuHasChildren(blocked)
        if await self._roles.menu_in_use(menu_id):
            raise MenuAssignedToRole(menu_id)

        await self._repository.delete_by_ids([menu_id])
        await self._session.commit()

    async def delete_cascade(self, menu_ids: Sequence[int]) -> None:
        """连着角色绑定一起删掉一批菜单。

        和单条删除的区别是这里不拦"已分配给角色"，而是顺手把绑定解掉——批量删的场景是整支
        菜单下线，逐条去角色里摘干净不现实。子菜单仍然要一起传进来，漏了的会变成孤儿。

        解绑走 role 模块的用例入口，两次写共用这一个会话，由这里一起提交。
        """
        blocked = await self._repository.find_blocked_parent(menu_ids)
        if blocked is not None:
            raise MenuHasChildren(blocked)

        await self._roles.unbind_menus(menu_ids)
        await self._repository.delete_by_ids(menu_ids)
        await self._session.commit()

    async def _require(self, menu_id: int) -> Menu:
        menu = await self._repository.find_by_id(menu_id)
        if menu is None:
            raise MenuNotFound(menu_id)
        return menu

    async def _ensure_can_save(self, menu: Menu, *, menu_id: int | None) -> None:
        """新增和修改共用的三条校验。`menu_id` 为 None 表示这是新增。"""
        if await self._repository.exists_name(
            parent_id=menu.parent_id, menu_name=menu.menu_name, exclude_id=menu_id
        ):
            raise MenuNameDuplicated(menu.menu_name, menu.parent_id)
        if menu.is_frame == FrameMode.EXTERNAL and not is_http_url(menu.path):
            raise ExternalMenuNeedsUrl(menu.path)
        await self._ensure_route_free(menu, menu_id=menu_id)

    async def _ensure_route_free(self, menu: Menu, *, menu_id: int | None) -> None:
        """路由地址和路由名不能和别的菜单撞。

        按钮不占路由，直接放行。剩下两类撞车的后果都在前端：同级下两个相同的 path 只会渲染
        出一条；两条 name 相同的路由，注册在后的会把先注册的顶掉，点进去打开的是另一个页面。
        后端两种情况都不会报错，所以只能在写入时拦。
        """
        if menu.menu_type == MenuType.BUTTON:
            return

        route_name = menu.route_name or menu.path
        for other in await self._repository.find_route_candidates(
            path=menu.path, route_name=route_name
        ):
            if other.id == menu_id:
                continue
            if menu.path.casefold() == other.path.casefold() and menu.parent_id == other.parent_id:
                raise MenuRouteDuplicated(menu.path, other.menu_name)
            other_route_name = other.route_name or other.path
            if (
                route_name.casefold() == other_route_name.casefold()
                and menu.menu_type == other.menu_type
            ):
                raise MenuRouteDuplicated(route_name, other.menu_name)
