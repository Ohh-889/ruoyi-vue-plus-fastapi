"""新增和修改租户套餐时能写的那些字段。"""

from __future__ import annotations

from dataclasses import dataclass

from app.modules.tenant.models import TenantPackage
from app.shared.enums import Status


@dataclass(frozen=True, slots=True)
class TenantPackageDraft:
    """一个套餐的全部可写内容。

    `menu_ids` 收 id 列表，编码成逗号串是模型的事。空列表是合法的：套餐可以先建出来占个名字，
    菜单后面再配。
    """

    package_name: str
    menu_ids: tuple[int, ...] = ()
    remark: str | None = None
    # 纯前端展示行为，勾父节点时连不连带子节点。默认跟 RuoYi 的建表默认值一致。
    menu_check_strictly: bool = True
    status: Status = Status.NORMAL

    def apply_to(self, package: TenantPackage) -> TenantPackage:
        """把入参写到套餐行上。新增和修改共用，各写一遍的话两边会各漏各的字段。

        改 `menu_ids` **不会**连带重算已经挂在这个套餐上的租户，和 RuoYi 一致：那是
        `GET /system/tenant/syncTenantPackage` 那条接口的事，得管理员显式点一次。
        """
        package.package_name = self.package_name
        package.remark = self.remark
        package.menu_check_strictly = self.menu_check_strictly
        package.status = self.status
        package.assign_menu_ids(self.menu_ids)
        return package
