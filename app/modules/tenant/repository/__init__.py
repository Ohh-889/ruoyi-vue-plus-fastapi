"""租户表和租户套餐表的持久化。

`sys_tenant` / `sys_tenant_package` 自己不带隔离列，查询条件只有软删除那一条。管理页的查询
因此**不受当前租户上下文影响**：超管切到别家租户之后，两个列表看到的仍然是全部数据。

两张表各一个仓储、各一个文件。排序白名单跟着自己那张表走，名字带表名前缀——两份都叫
`SORTABLE_FIELDS` 的话，接口层 import 错一份不会报错，表现是排序参数被当成非法字段拒掉。

包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。
"""

from app.modules.tenant.repository.tenant_package_repository import (
    TENANT_PACKAGE_SORTABLE_FIELDS,
    TenantPackageRepository,
)
from app.modules.tenant.repository.tenant_repository import (
    TENANT_SORTABLE_FIELDS,
    TenantRepository,
)

__all__ = [
    "TENANT_PACKAGE_SORTABLE_FIELDS",
    "TENANT_SORTABLE_FIELDS",
    "TenantPackageRepository",
    "TenantRepository",
]
