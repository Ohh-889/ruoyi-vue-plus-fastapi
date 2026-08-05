"""菜单列表的查询条件。

单独一个模块是为了让接口层、用例和仓储都能 import 它：放 `service.py` 的话，
`repository.py` 拿不到它（service 已经 import 了 repository，反过来就成环）。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.modules.menu.constants import MenuType, MenuVisibility
from app.shared.enums import Status


@dataclass(frozen=True, slots=True)
class MenuCriteria:
    """菜单列表支持的筛选条件，字段语义与传输协议无关。"""

    menu_name: str | None = None
    visible: MenuVisibility | None = None
    status: Status | None = None
    menu_type: MenuType | None = None
    parent_id: int | None = None
