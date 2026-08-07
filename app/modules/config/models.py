"""参数配置表。

参数属于租户：同一个键名各租户可以配不同的值，读的时候按当前租户取。不使用逻辑删除，
删参数就是真删，和 RuoYi 一致。
"""

from __future__ import annotations

from sqlalchemy import BigInteger, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.infra.db import TenantBase
from app.modules.config.constants import ConfigType


class Config(TenantBase):
    __tablename__ = "sys_config"
    __table_args__ = (
        # 同一个租户内键名不能重复。RuoYi 那张表上没有这条约束，只在 service 里查重，
        # 并发的两个新增都能通过查重，之后"按键名取值"就成了两行里挑一行，取到哪一行看
        # 查询顺序。
        UniqueConstraint("tenant_id", "config_key", name="uq_sys_config_tenant_id_config_key"),
        {"comment": "参数配置表"},
    )

    id: Mapped[int] = mapped_column(
        "config_id",
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="参数主键",
    )
    config_name: Mapped[str] = mapped_column(String(100), comment="参数名称")
    config_key: Mapped[str] = mapped_column(String(100), comment="参数键名")
    config_value: Mapped[str] = mapped_column(String(500), comment="参数键值")
    config_type: Mapped[str] = mapped_column(
        String(1),
        default=ConfigType.CUSTOM,
        server_default=ConfigType.CUSTOM.value,
        comment="系统内置（Y是 N否）",
    )
    remark: Mapped[str | None] = mapped_column(String(500), comment="备注")
