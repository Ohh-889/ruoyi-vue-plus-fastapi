"""租户列表的查询条件：筛选项加分页。"""

from __future__ import annotations

from app.core.pagination import RuoYiPageQuery
from app.modules.tenant.api.v1.schemas.tenant_filter_query import TenantFilterQuery


class TenantListQuery(TenantFilterQuery, RuoYiPageQuery):
    """`GET /system/tenant/list` 的入参，对应 RuoYi SysTenantBo + PageQuery。"""
