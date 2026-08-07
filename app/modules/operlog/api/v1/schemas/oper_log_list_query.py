"""操作日志列表的查询条件：筛选项加分页。"""

from __future__ import annotations

from app.core.pagination import RuoYiPageQuery
from app.modules.operlog.api.v1.schemas.oper_log_filter_query import OperLogFilterQuery


class OperLogListQuery(OperLogFilterQuery, RuoYiPageQuery):
    """`GET /monitor/operlog/list` 的入参，对应 RuoYi SysOperLogBo + PageQuery。"""
