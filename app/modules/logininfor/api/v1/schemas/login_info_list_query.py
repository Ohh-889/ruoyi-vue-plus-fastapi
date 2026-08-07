"""登录日志列表的查询条件：筛选项加分页。"""

from __future__ import annotations

from app.core.pagination import RuoYiPageQuery
from app.modules.logininfor.api.v1.schemas.login_info_filter_query import LoginInfoFilterQuery


class LoginInfoListQuery(LoginInfoFilterQuery, RuoYiPageQuery):
    """`GET /monitor/logininfor/list` 的入参，对应 RuoYi SysLogininforBo + PageQuery。"""
