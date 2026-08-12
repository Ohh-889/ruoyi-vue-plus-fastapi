"""菜单模块使用的固定取值。"""

from __future__ import annotations

from enum import IntEnum, StrEnum


class MenuPerm(StrEnum):
    """本模块各接口要求的权限标识。取值逐字对齐 RuoYi `SysMenuController` 上的注解。

    菜单接口在 RuoYi 那边是权限点和角色两道一起卡的：改菜单只有超管能做，看菜单再放开到
    租户管理员。角色那一道见路由上的 `require_role`。

    声明在自己模块里，不建全局权限码表：一张列着所有模块所有权限的表会变成谁都不敢删的
    文件，还把各模块的发版绑死。
    """

    LIST = "system:menu:list"
    QUERY = "system:menu:query"
    ADD = "system:menu:add"
    EDIT = "system:menu:edit"
    REMOVE = "system:menu:remove"


ROOT_MENU_ID = 0

# 超管手里的权限标识。前端的 `hasPermi` 认这个通配符，和 RuoYi 一致。
ALL_PERMISSIONS = "*:*:*"

LAYOUT_COMPONENT = "Layout"
PARENT_VIEW_COMPONENT = "ParentView"
INNER_LINK_COMPONENT = "InnerLink"

# 目录节点的重定向值。前端拿到它就知道这一级只是分组，面包屑上不可点。
NO_REDIRECT = "noRedirect"

# 租户管理那棵目录。配租户套餐时不作为可选项：套餐是用来限定租户能用什么的，把租户管理
# 放进去等于让租户自己能改自己的套餐。id 由初始菜单数据固定。
TENANT_MANAGEMENT_MENU_ID = 6

MENU_NAME_MAX_LENGTH = 50
PATH_MAX_LENGTH = 200
COMPONENT_MAX_LENGTH = 255
QUERY_PARAM_MAX_LENGTH = 255
PERMS_MAX_LENGTH = 100
ICON_MAX_LENGTH = 100
REMARK_MAX_LENGTH = 500

# 权限标识的格式，取自 RuoYi 的 RegexConstants.PERMISSION_STRING：三段式，后两段允许通配符。
# 空串放行，目录节点本来就没有权限标识。
PERMISSION_PATTERN = r"^$|^[a-zA-Z0-9_]+:[a-zA-Z0-9_*]+:[a-zA-Z0-9_*]+$"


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
