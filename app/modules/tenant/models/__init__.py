"""租户表和租户套餐表。

这两张表继承 AuditedBase 不是 TenantBase。`sys_tenant.tenant_id` 是这个租户自己的编号，不是
隔离列——别的表用它来标记数据属于谁，租户表自己没有上级租户。

租户编号是全局唯一的，包括已经软删除的那些，理由见 `Tenant.__table_args__`。

一个模型一个文件。包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。
"""

from app.modules.tenant.models.tenant import Tenant
from app.modules.tenant.models.tenant_package import TenantPackage

__all__ = ["Tenant", "TenantPackage"]
