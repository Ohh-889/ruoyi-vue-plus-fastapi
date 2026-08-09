"""一个租户套餐的对外表示。列表、详情和写入的响应都是它。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import format_datetime, serialize_long
from app.modules.tenant.dto import TenantPackageView


class TenantPackageResponse(BaseModel):
    """一个套餐，对应 RuoYi SysTenantPackageVo。

    `menuIds` 回的是数字数组，RuoYi 回的是逗号串。逗号分隔是这张表的存储形状，让它漏到接口上
    的话，菜单树、表单回填、导出每一处都要自己 split 一次，而漏掉一处的表现是菜单树整棵不勾。
    提交那一侧 RuoYi 本来收的就是数组，改完两边形状终于对上了。

    `createTime` 是这边加的：列表支持按它排序，不给出去的话排完看不出顺序对不对。
    """

    model_config = ConfigDict(populate_by_name=True)

    package_id: int | str = Field(alias="packageId")
    package_name: str | None = Field(None, alias="packageName")
    menu_ids: list[int] = Field(default_factory=list, alias="menuIds")
    remark: str | None = None
    menu_check_strictly: bool = Field(alias="menuCheckStrictly")
    status: str
    create_time: str | None = Field(None, alias="createTime")

    @classmethod
    def from_view(cls, view: TenantPackageView) -> TenantPackageResponse:
        return cls(
            package_id=serialize_long(view.id),
            package_name=view.package_name,
            menu_ids=view.menu_ids,
            remark=view.remark,
            menu_check_strictly=view.menu_check_strictly,
            status=view.status,
            create_time=format_datetime(view.created_at),
        )
