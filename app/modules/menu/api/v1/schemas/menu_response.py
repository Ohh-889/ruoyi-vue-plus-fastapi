"""一条菜单的对外表示。列表、详情、新增和修改的响应都是它。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import format_datetime, serialize_long
from app.modules.menu.service import MenuView


class MenuResponse(BaseModel):
    """一条菜单，对应 RuoYi SysMenuVo。

    `children` 恒为空数组：列表和详情返回的都是平铺结构，树由前端按 `parentId` 自己组
    （RuoYi-Vue 的 `handleTree`）。发一个永远空的字段是为了和 SysMenuVo 逐字段对齐，前端
    照搬过来不用改。

    `isFrame` / `isCache` 对外是字符串而不是数字：RuoYi 那两个字段声明成 String，前端的
    单选框拿 "0" / "1" 比较。
    """

    model_config = ConfigDict(populate_by_name=True)

    menu_id: int | str = Field(alias="menuId")
    menu_name: str = Field(alias="menuName")
    parent_id: int | str = Field(alias="parentId")
    order_num: int = Field(alias="orderNum")
    path: str
    component: str | None = None
    query_param: str | None = Field(None, alias="queryParam")
    is_frame: str = Field(alias="isFrame")
    is_cache: str = Field(alias="isCache")
    menu_type: str = Field(alias="menuType")
    visible: str
    status: str
    perms: str | None = None
    icon: str
    remark: str
    create_dept: int | str | None = Field(None, alias="createDept")
    create_time: str | None = Field(None, alias="createTime")
    children: list[MenuResponse] = Field(default_factory=list)

    @classmethod
    def from_view(cls, view: MenuView) -> MenuResponse:
        return cls(
            menu_id=serialize_long(view.id),
            menu_name=view.menu_name,
            parent_id=serialize_long(view.parent_id),
            order_num=view.order_num,
            path=view.path,
            component=view.component,
            query_param=view.query_param,
            is_frame=str(int(view.is_frame)),
            is_cache=str(int(view.is_cache)),
            menu_type=view.menu_type,
            visible=view.visible,
            status=view.status,
            perms=view.perms,
            icon=view.icon,
            remark=view.remark,
            create_dept=serialize_long(view.create_dept),
            create_time=format_datetime(view.created_at),
        )
