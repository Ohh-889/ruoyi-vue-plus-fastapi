"""一个租户套餐：开通租户时按它授菜单，之后靠 `syncTenantPackage` 重算。"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import BigInteger, Boolean, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.infra.db import AuditedBase
from app.infra.db.mixins import SoftDeleteMixin
from app.modules.tenant.constants import MENU_ID_SEPARATOR
from app.shared.enums import Status


class TenantPackage(SoftDeleteMixin, AuditedBase):
    __tablename__ = "sys_tenant_package"
    __table_args__ = ({"comment": "租户套餐表"},)

    id: Mapped[int] = mapped_column(
        "package_id",
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="租户套餐id",
    )
    package_name: Mapped[str | None] = mapped_column(String(20), comment="套餐名称")
    # 逗号分隔的菜单 id。3000 字符按 RuoYi 来，菜单多的套餐能存两百来个 id。
    # 存成关联表更规范，但那样和 RuoYi 的存量数据、前端提交的格式都对不上。
    menu_ids: Mapped[str | None] = mapped_column(String(3000), comment="关联菜单id")
    remark: Mapped[str | None] = mapped_column(String(200), comment="备注")
    # 菜单树勾选父节点时是否连带子节点，纯前端展示行为。
    menu_check_strictly: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="1", comment="菜单树选择项是否关联显示"
    )
    status: Mapped[str] = mapped_column(
        String(1),
        default=Status.NORMAL,
        server_default=Status.NORMAL.value,
        comment="状态（0正常 1停用）",
    )

    @property
    def menu_id_list(self) -> list[int]:
        """把 menu_ids 解析成 id 列表，空值给空列表。"""
        if not self.menu_ids:
            return []
        return [int(part) for part in self.menu_ids.split(MENU_ID_SEPARATOR) if part]

    def assign_menu_ids(self, menu_ids: Iterable[int]) -> None:
        """写这一列只走这里，编码和上面的解析待在一起，改分隔符不用两处找。

        一个菜单都没选时写空串不写 NULL，和 RuoYi 的 `insertByBo` 一致：前端拿到 null 要多判
        一次，而这一列本来就没有"没设置过"这种状态。

        长度由请求体先卡过一道（`TenantPackageSaveRequest`）。真超了这里不截断——截断之后接口
        回的是"保存成功"，而套餐里少了几个菜单，谁都不会发现。
        """
        self.menu_ids = MENU_ID_SEPARATOR.join(str(menu_id) for menu_id in menu_ids)
