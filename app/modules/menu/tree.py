"""把平铺的菜单行组成树，再翻译成前端要的两种结构：路由表和下拉树。

纯计算，不碰数据库，可以脱离 IO 单测。菜单是这个模块唯一称得上业务规则的地方——一条记录
在路由表里长成什么样，规则散在 `Menu` 的几个属性和这里的分支上。
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field

from app.modules.menu.constants import (
    INNER_LINK_COMPONENT,
    NO_REDIRECT,
    ROOT_MENU_ID,
    CacheMode,
    MenuType,
    MenuVisibility,
)
from app.modules.menu.models import Menu, is_http_url


@dataclass(slots=True)
class RouterMeta:
    """路由的展示信息，对应前端的 meta。"""

    title: str
    icon: str
    no_cache: bool | None = None
    link: str | None = None
    active_menu: str | None = None


@dataclass(slots=True)
class RouterView:
    """一条前端路由。空字段一律给 None，由接口层统一不输出。"""

    name: str
    path: str
    hidden: bool | None = None
    component: str | None = None
    query: str | None = None
    redirect: str | None = None
    always_show: bool | None = None
    meta: RouterMeta | None = None
    children: list[RouterView] = field(default_factory=list)


@dataclass(slots=True)
class MenuTreeNode:
    """菜单下拉树的一个节点。"""

    id: int
    parent_id: int
    label: str
    weight: int
    menu_type: str
    icon: str
    visible: str
    status: str
    children: list[MenuTreeNode] = field(default_factory=list)


def build_forest(menus: Sequence[Menu]) -> list[Menu]:
    """按 parent_id 把菜单串成树，返回挂在顶级下的那几棵。

    父菜单没跟着授权出来的节点整支不出现。这是路由表要的语义：一条 path 不以 `/` 开头的
    子路由挂到顶级上，前端渲染出来的地址是错的，宁可少一个菜单。下拉树那边相反，见
    `build_tree_select`。
    """
    children: dict[int, list[Menu]] = defaultdict(list)
    for menu in menus:
        children[menu.parent_id].append(menu)
    for menu in menus:
        menu.children = children[menu.id]
    return children[ROOT_MENU_ID]


def build_routers(menus: Sequence[Menu]) -> list[RouterView]:
    """把菜单树翻译成前端路由表。传进来的是根节点，子节点从 children 上取。

    路由 name 是 path 首字母大写加菜单 id。带上 id 是因为 name 在前端必须全局唯一，而不同
    目录下重名的 path 很常见。
    """
    routers: list[RouterView] = []
    for menu in menus:
        router = RouterView(
            name=f"{menu.route_name}{menu.id}",
            path=menu.router_path,
            hidden=menu.visible == MenuVisibility.HIDDEN,
            component=menu.component_info,
            query=menu.query_param,
            meta=_meta(menu),
        )
        if menu.children and menu.menu_type == MenuType.DIRECTORY:
            router.always_show = True
            router.redirect = NO_REDIRECT
            router.children = build_routers(menu.children)
        elif menu.is_menu_frame:
            # 一级菜单要包一层：外层只占住布局，页面在子路由上，所以外层不带 meta。
            router.meta = None
            router.children = [
                RouterView(
                    name=f"{_capitalize(menu.path)}{menu.id}",
                    path=menu.path,
                    component=menu.component,
                    query=menu.query_param,
                    meta=_meta(menu),
                )
            ]
        elif menu.parent_id == ROOT_MENU_ID and menu.is_inner_link:
            inner_path = Menu.inner_link_path(menu.path)
            router.path = "/"
            router.meta = RouterMeta(title=menu.menu_name, icon=menu.icon)
            router.children = [
                RouterView(
                    name=f"{_capitalize(inner_path)}{menu.id}",
                    path=inner_path,
                    component=INNER_LINK_COMPONENT,
                    meta=RouterMeta(title=menu.menu_name, icon=menu.icon, link=menu.path),
                )
            ]
        routers.append(router)
    return routers


def build_tree_select(menus: Sequence[Menu]) -> list[MenuTreeNode]:
    """把菜单组成下拉树。分配菜单权限的那些界面用它。

    父节点不在结果里的自己当根。按名称筛过之后命中的节点常常够不着父节点，丢掉它们的话
    界面上是一棵少了几支的树，而且看不出为什么少。
    """
    nodes = {
        menu.id: MenuTreeNode(
            id=menu.id,
            parent_id=menu.parent_id,
            label=menu.menu_name,
            weight=menu.order_num,
            menu_type=menu.menu_type,
            icon=menu.icon,
            visible=menu.visible,
            status=menu.status,
        )
        for menu in menus
    }
    roots: list[MenuTreeNode] = []
    for menu in menus:
        node = nodes[menu.id]
        parent = nodes.get(menu.parent_id)
        if parent is None:
            roots.append(node)
        else:
            parent.children.append(node)
    return roots


def _meta(menu: Menu) -> RouterMeta:
    return RouterMeta(
        title=menu.menu_name,
        icon=menu.icon,
        no_cache=menu.is_cache == CacheMode.NOT_CACHED,
        # 只有真是外部地址才给 link，否则前端会拿一个普通路由地址去开 iframe。
        link=menu.path if is_http_url(menu.path) else None,
        # remark 兼作"高亮哪个菜单"，只有写成路径的才认。
        active_menu=menu.remark if menu.remark.startswith("/") else None,
    )


def _capitalize(path: str) -> str:
    return path[:1].upper() + path[1:]
