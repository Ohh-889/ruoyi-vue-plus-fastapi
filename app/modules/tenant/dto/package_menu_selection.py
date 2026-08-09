"""套餐里配了哪些菜单，给菜单树回显用。"""

from __future__ import annotations

from dataclasses import dataclass

from app.modules.tenant.models import TenantPackage


@dataclass(frozen=True, slots=True)
class PackageMenuSelection:
    """一个租户套餐包含的菜单，以及前端菜单树该怎么勾。"""

    menu_ids: list[int]
    # 勾选父节点时是否连带子节点。为真时前端只认末级节点，父节点由它自己按子节点算出来。
    check_strictly: bool

    @classmethod
    def from_row(cls, package: TenantPackage) -> PackageMenuSelection:
        return cls(menu_ids=package.menu_id_list, check_strictly=package.menu_check_strictly)
