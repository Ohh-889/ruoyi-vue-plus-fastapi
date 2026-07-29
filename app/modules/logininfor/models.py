"""系统访问记录表。

这里只描述登录、登出和注册等认证事件最终落库的 sys_logininfor。日志采集和异步写入属于
后续认证日志用例，不放进 ORM 模型。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.infra.db import Base
from app.infra.db.tenant import TenantScoped

_EMPTY = text("''")


class LoginInfo(TenantScoped, Base):
    __tablename__ = "sys_logininfor"
    __table_args__ = (
        Index("ix_sys_logininfor_tenant_id_status", "tenant_id", "status"),
        Index("ix_sys_logininfor_tenant_id_login_time", "tenant_id", "login_time"),
        {"comment": "系统访问记录"},
    )

    id: Mapped[int] = mapped_column(
        "info_id",
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="访问ID",
    )
    user_name: Mapped[str] = mapped_column(
        String(50), default="", server_default=_EMPTY, comment="用户账号"
    )
    client_key: Mapped[str] = mapped_column(
        String(32), default="", server_default=_EMPTY, comment="客户端"
    )
    device_type: Mapped[str] = mapped_column(
        String(32), default="", server_default=_EMPTY, comment="设备类型"
    )
    ipaddr: Mapped[str] = mapped_column(
        String(128), default="", server_default=_EMPTY, comment="登录IP地址"
    )
    login_location: Mapped[str] = mapped_column(
        String(255), default="", server_default=_EMPTY, comment="登录地点"
    )
    browser: Mapped[str] = mapped_column(
        String(50), default="", server_default=_EMPTY, comment="浏览器类型"
    )
    os: Mapped[str] = mapped_column(
        String(50), default="", server_default=_EMPTY, comment="操作系统"
    )
    status: Mapped[str] = mapped_column(
        String(1), default="0", server_default="0", comment="登录状态（0成功 1失败）"
    )
    msg: Mapped[str] = mapped_column(
        String(255), default="", server_default=_EMPTY, comment="提示消息"
    )
    login_time: Mapped[datetime | None] = mapped_column(comment="访问时间")
