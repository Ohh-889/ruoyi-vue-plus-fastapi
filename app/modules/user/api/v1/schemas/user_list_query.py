"""用户列表的查询条件：筛选项加分页。"""

from __future__ import annotations

from app.core.pagination import RuoYiPageQuery
from app.modules.user.api.v1.schemas.user_filter_query import UserFilterQuery


class UserListQuery(UserFilterQuery, RuoYiPageQuery):
    """`GET /system/user/list` 的入参，对应 SysUserBo + PageQuery。"""
