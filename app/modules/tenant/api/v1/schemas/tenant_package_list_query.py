"""租户套餐列表的查询条件：筛选项加分页。"""

from __future__ import annotations

from app.core.pagination import RuoYiPageQuery
from app.modules.tenant.api.v1.schemas.tenant_package_filter_query import TenantPackageFilterQuery


class TenantPackageListQuery(TenantPackageFilterQuery, RuoYiPageQuery):
    """`GET /system/tenant/package/list` 的入参，对应 RuoYi SysTenantPackageBo + PageQuery。"""
