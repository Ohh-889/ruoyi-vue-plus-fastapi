"""一家租户。业务规则（能不能用、还能不能加人）就守在这个类上。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.infra.db import AuditedBase
from app.infra.db.mixins import SoftDeleteMixin
from app.modules.tenant.constants import UNLIMITED_ACCOUNTS
from app.modules.tenant.exceptions import (
    TenantAccountLimitReached,
    TenantDisabled,
    TenantExpired,
)
from app.shared.enums import Status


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
        default=Status.NORMAL,
        server_default=Status.NORMAL.value,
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
        if self.status != Status.NORMAL:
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
