"""菜单列表的查询条件。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.menu.constants import MENU_NAME_MAX_LENGTH, MenuType, MenuVisibility
from app.modules.menu.listing import MenuCriteria
from app.shared.enums import Status


class MenuListQuery(BaseModel):
    """菜单列表的查询条件，对应 RuoYi SysMenuBo 里被当成筛选项用的那几个字段。"""

    model_config = ConfigDict(populate_by_name=True)

    menu_name: str | None = Field(None, alias="menuName", max_length=MENU_NAME_MAX_LENGTH)
    visible: MenuVisibility | None = None
    status: Status | None = None
    menu_type: MenuType | None = Field(None, alias="menuType")
    parent_id: int | None = Field(None, alias="parentId", ge=0)

    def to_criteria(self) -> MenuCriteria:
        return MenuCriteria(
            menu_name=self.menu_name,
            visible=self.visible,
            status=self.status,
            menu_type=self.menu_type,
            parent_id=self.parent_id,
        )
