"""通知公告表。

公告属于租户，不使用逻辑删除：删公告就是真删，和 RuoYi 一致。

RuoYi 的 `notice_content` 是 longblob，Java 侧当字符串用。这里建成 LONGTEXT：内容本来就是
文本，用 blob 存会让库里的公告没法直接查看和检索，而容量两者一样。
"""

from __future__ import annotations

from sqlalchemy import BigInteger, Index, Integer, String, Text
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.infra.db import TenantBase
from app.modules.notice.constants import NoticeStatus


class Notice(TenantBase):
    __tablename__ = "sys_notice"
    __table_args__ = (
        # 列表就是"本租户的公告按主键翻页"，带上主键这一列能省掉排序。
        Index("ix_sys_notice_tenant_id_notice_id", "tenant_id", "notice_id"),
        {"comment": "通知公告表"},
    )

    id: Mapped[int] = mapped_column(
        "notice_id",
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="公告ID",
    )
    notice_title: Mapped[str] = mapped_column(String(50), comment="公告标题")
    notice_type: Mapped[str] = mapped_column(String(1), comment="公告类型（1通知 2公告）")
    notice_content: Mapped[str | None] = mapped_column(
        Text().with_variant(LONGTEXT, "mysql"), comment="公告内容"
    )
    status: Mapped[str] = mapped_column(
        String(1),
        default=NoticeStatus.NORMAL,
        server_default=NoticeStatus.NORMAL.value,
        comment="公告状态（0正常 1关闭）",
    )
    remark: Mapped[str | None] = mapped_column(String(255), comment="备注")
