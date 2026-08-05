"""菜单树加上"哪几个该勾中"。分配角色权限、配租户套餐都要这两样一起给。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import serialize_long
from app.modules.menu.api.v1.schemas.menu_tree_response import MenuTreeResponse
from app.modules.menu.service import MenuTreeSelection


class MenuTreeSelectResponse(BaseModel):
    """对应 RuoYi 的 MenuTreeSelectVo。"""

    model_config = ConfigDict(populate_by_name=True)

    checked_keys: list[int | str] = Field(alias="checkedKeys")
    menus: list[MenuTreeResponse]

    @classmethod
    def from_selection(cls, selection: MenuTreeSelection) -> MenuTreeSelectResponse:
        return cls(
            checked_keys=[serialize_long(menu_id) for menu_id in selection.checked_keys],
            menus=[MenuTreeResponse.from_node(node) for node in selection.menus],
        )
