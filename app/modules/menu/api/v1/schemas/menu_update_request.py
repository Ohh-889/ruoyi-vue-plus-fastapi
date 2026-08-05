"""修改菜单的请求体。"""

from __future__ import annotations

from pydantic import Field

from app.modules.menu.api.v1.schemas.menu_save_request import MenuSaveRequest


class MenuUpdateRequest(MenuSaveRequest):
    """比新增多一个菜单 id，放在 body 里而不是路径上，和 RuoYi 一致。"""

    menu_id: int = Field(alias="menuId", gt=0)
