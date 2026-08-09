"""租户模块的用例入口。外部模块只调这里的类，不碰 `models/` 和 `repository/`。

一个 service 一个文件，四个各管一件事：

- `TenantService` —— 登录、注册、菜单树要问的那几件事，加租户管理页的查询。构造不需要会话
  之外的任何东西，所以 auth、user、menu 拿的是它。
- `TenantAdminService` —— 租户管理的增删改和三条同步接口，一次调用一个事务。它要拖上部门、
  角色、用户、字典、参数五个上下文，混进上面那个类会让登录的对象图跟着一起长。
- `TenantPackageService` —— 套餐的增删改查。它只碰自己那张表，加一次"有没有租户在用"的点查。
- `DynamicTenantService` —— 超管把自己的数据视角切到别家租户。只碰 redis 和一次存在性校验。

规则本身在 `models/` 的实体上，用例的出入参在 `dto/`，这几个类只负责把行取出来、按顺序调用。

包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。
"""

from app.modules.tenant.service.dynamic_tenant_service import DynamicTenantService
from app.modules.tenant.service.tenant_admin_service import TenantAdminService
from app.modules.tenant.service.tenant_package_service import TenantPackageService
from app.modules.tenant.service.tenant_service import TenantService

__all__ = [
    "DynamicTenantService",
    "TenantAdminService",
    "TenantPackageService",
    "TenantService",
]
