"""OSS 对象存储记录表。

这里只保存对象的元数据，文件内容仍由具体的对象存储服务管理。ext1 保留 RuoYi 的 JSON 字符串
存储方式，字段结构由后续上传、读取用例负责校验。
"""

from __future__ import annotations

from sqlalchemy import BigInteger, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.infra.db import TenantBase

_EMPTY = text("''")


class Oss(TenantBase):
    __tablename__ = "sys_oss"
    __table_args__ = (
        Index("ix_sys_oss_tenant_id_oss_id", "tenant_id", "oss_id"),
        {"comment": "OSS对象存储表"},
    )

    id: Mapped[int] = mapped_column(
        "oss_id",
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="对象存储主键",
    )
    file_name: Mapped[str] = mapped_column(
        String(255), default="", server_default=_EMPTY, comment="文件名"
    )
    original_name: Mapped[str] = mapped_column(
        String(255), default="", server_default=_EMPTY, comment="原名"
    )
    file_suffix: Mapped[str] = mapped_column(
        String(10), default="", server_default=_EMPTY, comment="文件后缀名"
    )
    url: Mapped[str] = mapped_column(String(500), comment="URL地址")
    ext1: Mapped[str | None] = mapped_column(Text, comment="扩展字段")
    service: Mapped[str] = mapped_column(
        String(20), default="minio", server_default="minio", comment="服务商"
    )
