"""字典类型表和字典数据表。

两张表靠 `dict_type` 这个字符串关联，不建外键，和 RuoYi 一致：字典类型改名时两张表要一起改
（见 `service.py` 的 `update_type`），有外键反而挡住这次改名。

都不使用逻辑删除：删字典就是真删。
"""

from __future__ import annotations

from sqlalchemy import BigInteger, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.infra.db import TenantBase
from app.modules.dict.constants import YesNo


class DictType(TenantBase):
    __tablename__ = "sys_dict_type"
    __table_args__ = (
        # 同一个租户内字典类型不能重名。唯一索引是最后一道：并发的两个新增都能通过用例里的
        # 查重，只有数据库拦得住。
        UniqueConstraint("tenant_id", "dict_type", name="uq_sys_dict_type_tenant_id_dict_type"),
        {"comment": "字典类型表"},
    )

    id: Mapped[int] = mapped_column(
        "dict_id",
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="字典主键",
    )
    dict_name: Mapped[str] = mapped_column(String(100), comment="字典名称")
    dict_type: Mapped[str] = mapped_column(String(100), comment="字典类型")
    remark: Mapped[str | None] = mapped_column(String(500), comment="备注")


class DictData(TenantBase):
    __tablename__ = "sys_dict_data"
    __table_args__ = (
        # 前端每开一个页面就按类型取一次字典，这是本模块最热的查询。RuoYi 那张表上没有这个
        # 索引，字典数据积累起来之后每次都是全表扫。
        Index("ix_sys_dict_data_tenant_id_dict_type", "tenant_id", "dict_type"),
        {"comment": "字典数据表"},
    )

    id: Mapped[int] = mapped_column(
        "dict_code",
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="字典编码",
    )
    dict_sort: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", comment="字典排序"
    )
    dict_label: Mapped[str] = mapped_column(String(100), comment="字典标签")
    dict_value: Mapped[str] = mapped_column(String(100), comment="字典键值")
    dict_type: Mapped[str] = mapped_column(String(100), comment="字典类型")
    css_class: Mapped[str | None] = mapped_column(String(100), comment="样式属性（其他样式扩展）")
    list_class: Mapped[str | None] = mapped_column(String(100), comment="表格回显样式")
    is_default: Mapped[str] = mapped_column(
        String(1),
        default=YesNo.NO,
        server_default=YesNo.NO.value,
        comment="是否默认（Y是 N否）",
    )
    remark: Mapped[str | None] = mapped_column(String(500), comment="备注")
