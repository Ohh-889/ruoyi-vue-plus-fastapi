"""操作日志持久化模型。

`app.core.operlog` 负责采集和排队，本模块只描述最终落库的 sys_oper_log。两层通过后续的
DbSink 连接，ORM 模型不反向侵入采集层。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.infra.db import Base
from app.infra.db.tenant import TenantScoped

_EMPTY = text("''")


class OperLog(TenantScoped, Base):
    __tablename__ = "sys_oper_log"
    __table_args__ = (
        Index("ix_sys_oper_log_tenant_id_business_type", "tenant_id", "business_type"),
        Index("ix_sys_oper_log_tenant_id_status", "tenant_id", "status"),
        Index("ix_sys_oper_log_tenant_id_oper_time", "tenant_id", "oper_time"),
        {"comment": "操作日志记录"},
    )

    id: Mapped[int] = mapped_column(
        "oper_id",
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="日志主键",
    )
    title: Mapped[str] = mapped_column(
        String(50), default="", server_default=_EMPTY, comment="模块标题"
    )
    business_type: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", comment="业务类型"
    )
    method: Mapped[str] = mapped_column(
        String(100), default="", server_default=_EMPTY, comment="方法名称"
    )
    request_method: Mapped[str] = mapped_column(
        String(10), default="", server_default=_EMPTY, comment="请求方式"
    )
    operator_type: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", comment="操作类别"
    )
    oper_name: Mapped[str] = mapped_column(
        String(50), default="", server_default=_EMPTY, comment="操作人员"
    )
    dept_name: Mapped[str] = mapped_column(
        String(50), default="", server_default=_EMPTY, comment="部门名称"
    )
    oper_url: Mapped[str] = mapped_column(
        String(255), default="", server_default=_EMPTY, comment="请求URL"
    )
    oper_ip: Mapped[str] = mapped_column(
        String(128), default="", server_default=_EMPTY, comment="主机地址"
    )
    oper_location: Mapped[str] = mapped_column(
        String(255), default="", server_default=_EMPTY, comment="操作地点"
    )
    oper_param: Mapped[str] = mapped_column(
        String(4000), default="", server_default=_EMPTY, comment="请求参数"
    )
    json_result: Mapped[str] = mapped_column(
        String(4000), default="", server_default=_EMPTY, comment="返回参数"
    )
    status: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", comment="操作状态（0正常 1异常）"
    )
    error_msg: Mapped[str] = mapped_column(
        String(4000), default="", server_default=_EMPTY, comment="错误消息"
    )
    oper_time: Mapped[datetime | None] = mapped_column(comment="操作时间")
    cost_time: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0", comment="消耗时间"
    )
