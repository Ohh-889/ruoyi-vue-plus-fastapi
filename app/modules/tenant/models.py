"""租户表和租户套餐表。

这两张表继承 AuditedBase 不是 TenantBase。`sys_tenant.tenant_id` 是这个租户自己的编号，不是
隔离列——别的表用它来标记数据属于谁，租户表自己没有上级租户。

租户编号是全局唯一的，包括已经软删除的那些，理由见 Tenant.__table_args__。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.infra.db import AuditedBase
from app.infra.db.mixins import SoftDeleteMixin
from app.modules.tenant.constants import (
    MENU_ID_SEPARATOR,
    UNLIMITED_ACCOUNTS,
    TenantStatus,
)
from app.modules.tenant.exceptions import (
    TenantAccountLimitReached,
    TenantDisabled,
    TenantExpired,
)


class Tenant(SoftDeleteMixin, AuditedBase):
    __tablename__ = "sys_tenant"
    __table_args__ = (
        # 唯一约束**故意把软删除的行也算进去**，租户编号用过就不能再用。停用一个租户之后，
        # 它名下的用户、部门数据仍然躺在库里带着这个编号，新租户复用同一个编号就会直接读到
        # 上一个租户的数据。撞唯一索引正是想要的结果。
        UniqueConstraint("tenant_id", name="uq_sys_tenant_tenant_id"),
        {"comment": "租户表"},
    )

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="id",
    )
    # 这一列才是别的表 tenant_id 指向的值，主键 id 只在租户管理界面内部用。
    tenant_id: Mapped[str] = mapped_column(String(20), comment="租户编号")
    contact_user_name: Mapped[str | None] = mapped_column(String(20), comment="联系人")
    contact_phone: Mapped[str | None] = mapped_column(String(20), comment="联系电话")
    company_name: Mapped[str | None] = mapped_column(String(30), comment="企业名称")
    license_number: Mapped[str | None] = mapped_column(String(30), comment="统一社会信用代码")
    address: Mapped[str | None] = mapped_column(String(200), comment="地址")
    intro: Mapped[str | None] = mapped_column(String(200), comment="企业简介")
    domain: Mapped[str | None] = mapped_column(String(200), comment="域名")
    remark: Mapped[str | None] = mapped_column(String(200), comment="备注")
    # 指向 sys_tenant_package.package_id，不建外键。
    package_id: Mapped[int | None] = mapped_column(BigInteger, comment="租户套餐编号")
    # 留空表示永不过期。
    expire_time: Mapped[datetime | None] = mapped_column(comment="过期时间")
    account_count: Mapped[int] = mapped_column(
        Integer,
        default=UNLIMITED_ACCOUNTS,
        server_default=str(UNLIMITED_ACCOUNTS),
        comment="用户数量（-1不限制）",
    )
    status: Mapped[str] = mapped_column(
        String(1),
        default=TenantStatus.NORMAL,
        server_default=TenantStatus.NORMAL.value,
        comment="租户状态（0正常 1停用）",
    )

    def is_expired(self, now: datetime | None = None) -> bool:
        """过没过期。expire_time 为空表示永不过期。

        expire_time 是不带时区的，传进来的 now 必须和写库时用的是同一个时区，否则跨时区部署
        会差出几个小时，而且不会有任何地方报错。
        """
        if self.expire_time is None:
            return False
        return self.expire_time <= (now if now is not None else datetime.now())

    def ensure_usable(self, now: datetime | None = None) -> None:
        """这个租户现在能不能用。登录和所有写入路径都要过这一道。

        停用和过期分开抛，前端要引导到不同的地方：一个是找管理员，一个是去续费。
        """
        if self.status != TenantStatus.NORMAL:
            raise TenantDisabled(self.tenant_id)
        if self.is_expired(now):
            raise TenantExpired(self.tenant_id)

    def ensure_can_add_account(self, current_count: int) -> None:
        """还能不能再建一个用户。

        account_count 为 -1 表示不限，直接拿它比大小的话，任何租户加第一个用户就会被挡下。
        """
        if self.account_count == UNLIMITED_ACCOUNTS:
            return
        if current_count >= self.account_count:
            raise TenantAccountLimitReached(self.tenant_id, self.account_count)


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
        default=TenantStatus.NORMAL,
        server_default=TenantStatus.NORMAL.value,
        comment="状态（0正常 1停用）",
    )

    @property
    def menu_id_list(self) -> list[int]:
        """把 menu_ids 解析成 id 列表，空值给空列表。"""
        if not self.menu_ids:
            return []
        return [int(part) for part in self.menu_ids.split(MENU_ID_SEPARATOR) if part]
