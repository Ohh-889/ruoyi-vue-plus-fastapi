"""菜单模型使用的固定取值。"""

from __future__ import annotations

from enum import IntEnum, StrEnum

ROOT_MENU_ID = 0

LAYOUT_COMPONENT = "Layout"
PARENT_VIEW_COMPONENT = "ParentView"
INNER_LINK_COMPONENT = "InnerLink"


class FrameMode(IntEnum):
    """是否为外链。取值沿用 RuoYi：0 是外链，1 不是外链。"""

    EXTERNAL = 0
    INTERNAL = 1


class CacheMode(IntEnum):
    """是否缓存。取值沿用 RuoYi：0 缓存，1 不缓存。"""

    CACHED = 0
    NOT_CACHED = 1


class MenuType(StrEnum):
    """菜单节点类型。"""

    DIRECTORY = "M"
    MENU = "C"
    BUTTON = "F"


class MenuVisibility(StrEnum):
    """菜单是否显示。"""

    VISIBLE = "0"
    HIDDEN = "1"
