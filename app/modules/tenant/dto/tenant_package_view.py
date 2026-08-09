"""一个租户套餐的对外视图。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.modules.tenant.models import TenantPackage


@dataclass(frozen=True, slots=True)
class TenantPackageView:
    """套餐管理页的列表、详情和导出都用它。

    `menu_ids` 是解析好的 id 列表，不是库里那个逗号串：逗号分隔是这张表的存储形状，让它一路
    漏到接口上，前端每处都得自己 split 一次。
    """

    id: int
    package_name: str | None
    menu_ids: list[int]
    remark: str | None
    menu_check_strictly: bool
    status: str
    created_at: datetime | None

    @classmethod
    def from_row(cls, package: TenantPackage) -> TenantPackageView:
        return cls(
            id=package.id,
            package_name=package.package_name,
            menu_ids=package.menu_id_list,
            remark=package.remark,
            menu_check_strictly=package.menu_check_strictly,
            status=package.status,
            created_at=package.created_at,
        )
