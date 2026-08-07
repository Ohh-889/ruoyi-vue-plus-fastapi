"""角色列表的查询条件：筛选项加分页。"""

from __future__ import annotations

from app.core.pagination import RuoYiPageQuery
from app.modules.role.api.v1.schemas.role_filter_query import RoleFilterQuery


class RoleListQuery(RoleFilterQuery, RuoYiPageQuery):
    """`GET /system/role/list` 的入参，对应 RuoYi SysRoleBo + PageQuery。"""
