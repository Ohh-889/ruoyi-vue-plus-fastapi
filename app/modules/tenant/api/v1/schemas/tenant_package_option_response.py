"""套餐下拉框里的一项。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import serialize_long
from app.modules.tenant.dto import TenantPackageOption


class TenantPackageOptionResponse(BaseModel):
    """`GET /system/tenant/package/selectList` 的一项。

    RuoYi 那条回的是完整 VO。这里只给编号和名称：下拉框用不上 `menuIds`，而那一列最长 3000
    字符，一个部署几十个套餐就是几十份白传的菜单 id。要完整字段的地方走 `/list`。
    """

    model_config = ConfigDict(populate_by_name=True)

    package_id: int | str = Field(alias="packageId")
    package_name: str | None = Field(None, alias="packageName")

    @classmethod
    def from_option(cls, option: TenantPackageOption) -> TenantPackageOptionResponse:
        return cls(package_id=serialize_long(option.id), package_name=option.package_name)
