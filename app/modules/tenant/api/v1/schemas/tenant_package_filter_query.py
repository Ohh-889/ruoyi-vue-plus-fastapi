"""租户套餐的筛选条件，不含分页。

导出接口直接收它：导出的是筛选条件命中的全部数据，分页参数收下来也不会生效。列表接口收
`TenantPackageListQuery`，那个在这些字段之上加了分页。
"""

from __future__ import annotations

from pydantic import Field, model_validator

from app.core.pagination import RuoYiBaseQuery, SortQuery
from app.core.serialization import to_database_time
from app.modules.tenant.constants import PACKAGE_NAME_MAX_LENGTH
from app.modules.tenant.listing import TenantPackageCriteria
from app.modules.tenant.repository import TENANT_PACKAGE_SORTABLE_FIELDS
from app.shared.enums import Status


class TenantPackageFilterQuery(SortQuery, RuoYiBaseQuery):
    """套餐列表支持的筛选项，对应 RuoYi SysTenantPackageBo。

    名称模糊、状态等值，和 RuoYi `buildQueryWrapper` 一致。它那边还会把 `menuIds`、`remark`
    当查询字段收下来，但一个都没拼进 where，这里不收。
    """

    package_name: str | None = Field(None, alias="packageName", max_length=PACKAGE_NAME_MAX_LENGTH)
    status: Status | None = None

    @model_validator(mode="after")
    def _validate_sort_fields(self) -> TenantPackageFilterQuery:
        self.check_sort_fields(TENANT_PACKAGE_SORTABLE_FIELDS)
        return self

    def to_criteria(self) -> TenantPackageCriteria:
        return TenantPackageCriteria(
            package_name=self.package_name,
            status=self.status,
            created_from=to_database_time(self.range_begin),
            created_to=to_database_time(self.range_end),
            sort=self.to_sort(),
        )
