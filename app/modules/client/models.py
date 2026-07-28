"""系统授权客户端表。

这里只描述客户端配置。client_secret 如何校验、client_id 如何生成，以及授权类型是否合法，
属于后续客户端管理和认证服务的业务规则。
"""

from __future__ import annotations

from sqlalchemy import BigInteger, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.infra.db import AuditedBase
from app.infra.db.mixins import SoftDeleteMixin
from app.modules.client.constants import (
    DEFAULT_ACTIVE_TIMEOUT_SECONDS,
    DEFAULT_TOKEN_TIMEOUT_SECONDS,
)
from app.shared.enums import Status


class Client(SoftDeleteMixin, AuditedBase):
    __tablename__ = "sys_client"
    __table_args__ = ({"comment": "系统授权表"},)

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="id",
    )
    client_id: Mapped[str | None] = mapped_column(String(64), comment="客户端id")
    client_key: Mapped[str | None] = mapped_column(String(32), comment="客户端key")
    client_secret: Mapped[str | None] = mapped_column(String(255), comment="客户端秘钥")
    grant_type: Mapped[str | None] = mapped_column(String(255), comment="授权类型")
    device_type: Mapped[str | None] = mapped_column(String(32), comment="设备类型")
    active_timeout: Mapped[int] = mapped_column(
        Integer,
        default=DEFAULT_ACTIVE_TIMEOUT_SECONDS,
        server_default=str(DEFAULT_ACTIVE_TIMEOUT_SECONDS),
        comment="token活跃超时时间",
    )
    timeout: Mapped[int] = mapped_column(
        Integer,
        default=DEFAULT_TOKEN_TIMEOUT_SECONDS,
        server_default=str(DEFAULT_TOKEN_TIMEOUT_SECONDS),
        comment="token固定超时时间",
    )
    status: Mapped[str] = mapped_column(
        String(1),
        default=Status.NORMAL,
        server_default=Status.NORMAL.value,
        comment="状态（0正常 1停用）",
    )
