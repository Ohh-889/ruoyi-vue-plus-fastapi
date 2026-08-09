"""v1 的对外契约。改这个包里任何一个文件就是在改 API 兼容性。

字段名沿用 RuoYi 的 SysTenantBo / SysTenantVo / SysTenantPackageBo / SysTenantPackageVo，
迁过来的前端不用改。唯一改了形状的是套餐的 `menuIds`：这边收发都是数字数组，RuoYi 回的是
逗号串，理由写在 `TenantPackageResponse` 上。

这些类型不出这个包。用例收发的是 `listing/` 和 `dto/` 里的内部类型，两边靠请求体上的
`to_*()` 和响应体上的 `from_*()` 接起来。出 v2 时新建一个 `api/v2/schemas/` 就够了，
用例一行不用动。

一个契约一个文件。租户的新增和修改共用的那些字段在 `TenantProfileRequest` 上——两个请求体各自
还多出几项，而且多出来的不一样，谁继承谁都会拖进不该有的字段；套餐那两个恰好是包含关系，
所以修改直接继承新增。

包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。
"""

from app.modules.tenant.api.v1.schemas.sync_package_query import SyncPackageQuery
from app.modules.tenant.api.v1.schemas.tenant_export_row import TenantExportRow
from app.modules.tenant.api.v1.schemas.tenant_filter_query import TenantFilterQuery
from app.modules.tenant.api.v1.schemas.tenant_list_query import TenantListQuery
from app.modules.tenant.api.v1.schemas.tenant_package_export_row import TenantPackageExportRow
from app.modules.tenant.api.v1.schemas.tenant_package_filter_query import TenantPackageFilterQuery
from app.modules.tenant.api.v1.schemas.tenant_package_list_query import TenantPackageListQuery
from app.modules.tenant.api.v1.schemas.tenant_package_option_response import (
    TenantPackageOptionResponse,
)
from app.modules.tenant.api.v1.schemas.tenant_package_response import TenantPackageResponse
from app.modules.tenant.api.v1.schemas.tenant_package_save_request import TenantPackageSaveRequest
from app.modules.tenant.api.v1.schemas.tenant_package_status_request import (
    TenantPackageStatusRequest,
)
from app.modules.tenant.api.v1.schemas.tenant_package_update_request import (
    TenantPackageUpdateRequest,
)
from app.modules.tenant.api.v1.schemas.tenant_profile_request import TenantProfileRequest
from app.modules.tenant.api.v1.schemas.tenant_response import TenantResponse
from app.modules.tenant.api.v1.schemas.tenant_save_request import TenantSaveRequest
from app.modules.tenant.api.v1.schemas.tenant_status_request import TenantStatusRequest
from app.modules.tenant.api.v1.schemas.tenant_update_request import TenantUpdateRequest

__all__ = [
    "SyncPackageQuery",
    "TenantExportRow",
    "TenantFilterQuery",
    "TenantListQuery",
    "TenantPackageExportRow",
    "TenantPackageFilterQuery",
    "TenantPackageListQuery",
    "TenantPackageOptionResponse",
    "TenantPackageResponse",
    "TenantPackageSaveRequest",
    "TenantPackageStatusRequest",
    "TenantPackageUpdateRequest",
    "TenantProfileRequest",
    "TenantResponse",
    "TenantSaveRequest",
    "TenantStatusRequest",
    "TenantUpdateRequest",
]
