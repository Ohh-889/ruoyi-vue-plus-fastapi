"""新增菜单的请求体。修改菜单在它基础上加一个 id，见 `menu_update_request.py`。"""

from __future__ import annotations

import json

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.menu.constants import (
    COMPONENT_MAX_LENGTH,
    ICON_MAX_LENGTH,
    MENU_NAME_MAX_LENGTH,
    PATH_MAX_LENGTH,
    PERMISSION_PATTERN,
    PERMS_MAX_LENGTH,
    QUERY_PARAM_MAX_LENGTH,
    REMARK_MAX_LENGTH,
    ROOT_MENU_ID,
    CacheMode,
    FrameMode,
    MenuType,
    MenuVisibility,
)
from app.modules.menu.service import MenuDraft
from app.shared.enums import Status


class MenuSaveRequest(BaseModel):
    """新增菜单的请求体，对应 RuoYi SysMenuBo。"""

    model_config = ConfigDict(populate_by_name=True)

    parent_id: int = Field(ROOT_MENU_ID, alias="parentId", ge=0, description="父菜单ID，0 是顶级")
    menu_name: str = Field(alias="menuName", min_length=1, max_length=MENU_NAME_MAX_LENGTH)
    order_num: int = Field(alias="orderNum", description="同级里的显示顺序")
    menu_type: MenuType = Field(alias="menuType", description="M目录 C菜单 F按钮")
    path: str = Field("", max_length=PATH_MAX_LENGTH, description="路由地址")
    component: str | None = Field(None, max_length=COMPONENT_MAX_LENGTH, description="组件路径")
    query_param: str | None = Field(
        None, alias="queryParam", max_length=QUERY_PARAM_MAX_LENGTH, description="路由参数，JSON"
    )
    is_frame: FrameMode = Field(FrameMode.INTERNAL, alias="isFrame", description="0是外链 1不是")
    is_cache: CacheMode = Field(CacheMode.CACHED, alias="isCache", description="0缓存 1不缓存")
    visible: MenuVisibility = MenuVisibility.VISIBLE
    status: Status = Status.NORMAL
    perms: str | None = Field(
        None, max_length=PERMS_MAX_LENGTH, pattern=PERMISSION_PATTERN, description="权限标识"
    )
    icon: str = Field("#", max_length=ICON_MAX_LENGTH)
    remark: str = Field("", max_length=REMARK_MAX_LENGTH)

    @field_validator("query_param")
    @classmethod
    def _validate_query_param(cls, value: str | None) -> str | None:
        """路由参数必须是一个 JSON 对象。

        前端把它原样喂给路由的 query，塞进来一个数组或者一段裸文本的话，出错的地方在浏览器
        里，回头查不到是这条菜单配错了。
        """
        if not value:
            return value
        try:
            parsed = json.loads(value)
        except ValueError as exc:
            raise ValueError("路由参数必须符合 JSON 格式") from exc
        if not isinstance(parsed, dict):
            raise ValueError("路由参数必须是一个 JSON 对象")
        return value

    def to_draft(self) -> MenuDraft:
        return MenuDraft(
            menu_name=self.menu_name,
            menu_type=self.menu_type,
            order_num=self.order_num,
            parent_id=self.parent_id,
            path=self.path,
            component=self.component,
            query_param=self.query_param,
            is_frame=self.is_frame,
            is_cache=self.is_cache,
            visible=self.visible,
            status=self.status,
            perms=self.perms,
            icon=self.icon,
            remark=self.remark,
        )
