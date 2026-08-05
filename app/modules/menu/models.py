"""菜单权限表。

菜单是全平台共享的资源，不属于某一个租户，所以继承 AuditedBase 而不是 TenantBase。
租户套餐通过 menu_ids 决定租户能使用哪些菜单。

parent_name 和 children 是构建菜单树时使用的临时数据，不是 sys_menu 的表列。
"""

from __future__ import annotations

from sqlalchemy import BigInteger, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.infra.db import AuditedBase
from app.modules.menu.constants import (
    INNER_LINK_COMPONENT,
    LAYOUT_COMPONENT,
    PARENT_VIEW_COMPONENT,
    ROOT_MENU_ID,
    CacheMode,
    FrameMode,
    MenuType,
    MenuVisibility,
)
from app.shared.enums import Status

_EMPTY = text("''")


def is_http_url(path: str) -> bool:
    """路由地址是不是一个 http(s) 地址。外链菜单和内链组件都按它判断。"""
    return path.lower().startswith(("http://", "https://"))


class Menu(AuditedBase):
    __tablename__ = "sys_menu"
    __table_args__ = ({"comment": "菜单权限表"},)

    id: Mapped[int] = mapped_column(
        "menu_id",
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="菜单ID",
    )
    menu_name: Mapped[str] = mapped_column(String(50), comment="菜单名称")
    parent_id: Mapped[int] = mapped_column(
        BigInteger,
        default=ROOT_MENU_ID,
        server_default=str(ROOT_MENU_ID),
        comment="父菜单ID",
    )
    order_num: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", comment="显示顺序"
    )
    path: Mapped[str] = mapped_column(
        String(200), default="", server_default=_EMPTY, comment="路由地址"
    )
    component: Mapped[str | None] = mapped_column(String(255), comment="组件路径")
    query_param: Mapped[str | None] = mapped_column(String(255), comment="路由参数")
    is_frame: Mapped[int] = mapped_column(
        Integer,
        default=FrameMode.INTERNAL,
        server_default=str(FrameMode.INTERNAL.value),
        comment="是否为外链（0是 1否）",
    )
    is_cache: Mapped[int] = mapped_column(
        Integer,
        default=CacheMode.CACHED,
        server_default=str(CacheMode.CACHED.value),
        comment="是否缓存（0缓存 1不缓存）",
    )
    menu_type: Mapped[str] = mapped_column(
        String(1), default="", server_default=_EMPTY, comment="菜单类型（M目录 C菜单 F按钮）"
    )
    visible: Mapped[str] = mapped_column(
        String(1),
        default=MenuVisibility.VISIBLE,
        server_default=MenuVisibility.VISIBLE.value,
        comment="显示状态（0显示 1隐藏）",
    )
    status: Mapped[str] = mapped_column(
        String(1),
        default=Status.NORMAL,
        server_default=Status.NORMAL.value,
        comment="菜单状态（0正常 1停用）",
    )
    perms: Mapped[str | None] = mapped_column(String(100), comment="权限标识")
    icon: Mapped[str] = mapped_column(
        String(100), default="#", server_default="#", comment="菜单图标"
    )
    remark: Mapped[str] = mapped_column(
        String(500), default="", server_default=_EMPTY, comment="备注"
    )

    @property
    def parent_name(self) -> str | None:
        """构建树或联表查询时附加的父菜单名称。"""
        return self.__dict__.get("_parent_name")

    @parent_name.setter
    def parent_name(self, value: str | None) -> None:
        self.__dict__["_parent_name"] = value

    @property
    def children(self) -> list[Menu]:
        """构建菜单树时附加的子菜单，不建立 ORM 外键关系。"""
        return self.__dict__.setdefault("_children", [])

    @children.setter
    def children(self, value: list[Menu]) -> None:
        self.__dict__["_children"] = value

    @property
    def route_name(self) -> str:
        """获取前端路由名称。"""
        route_name = self.path[:1].upper() + self.path[1:]
        return "" if self.is_menu_frame else route_name

    @property
    def router_path(self) -> str:
        """获取前端路由地址。"""
        if self.parent_id != ROOT_MENU_ID and self.is_inner_link:
            return self.inner_link_path(self.path)
        if (
            self.parent_id == ROOT_MENU_ID
            and self.menu_type == MenuType.DIRECTORY
            and self.is_frame == FrameMode.INTERNAL
        ):
            return f"/{self.path}"
        if self.is_menu_frame:
            return "/"
        return self.path

    @property
    def component_info(self) -> str:
        """获取前端组件标识或组件路径。"""
        if self.component and not self.is_menu_frame:
            return self.component
        if not self.component and self.parent_id != ROOT_MENU_ID and self.is_inner_link:
            return INNER_LINK_COMPONENT
        if not self.component and self.is_parent_view:
            return PARENT_VIEW_COMPONENT
        return LAYOUT_COMPONENT

    @property
    def is_menu_frame(self) -> bool:
        """是否为一级菜单内部跳转。"""
        return (
            self.parent_id == ROOT_MENU_ID
            and self.menu_type == MenuType.MENU
            and self.is_frame == FrameMode.INTERNAL
        )

    @property
    def is_inner_link(self) -> bool:
        """是否为使用内链组件打开的 HTTP(S) 地址。"""
        return self.is_frame == FrameMode.INTERNAL and is_http_url(self.path)

    @property
    def is_parent_view(self) -> bool:
        """是否为非顶级目录。"""
        return self.parent_id != ROOT_MENU_ID and self.menu_type == MenuType.DIRECTORY

    @staticmethod
    def inner_link_path(path: str) -> str:
        """把内链 URL 转成前端路由可使用的路径。"""
        result = path
        for source, target in (
            ("http://", ""),
            ("https://", ""),
            ("www.", ""),
            (".", "/"),
            (":", "/"),
        ):
            result = result.replace(source, target)
        return result
