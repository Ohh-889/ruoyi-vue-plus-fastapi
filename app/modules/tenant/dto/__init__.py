"""用例的出入参。service 收它们、也回它们，和传输协议无关。

从 `service.py` 里搬出来单独成包，是因为写侧、读侧、套餐三块用例各占一个文件之后，这些类型
被其中好几个共用：留在任何一个 service 文件里，另外两个 import 它就得反过来指着同级模块，
读的人还得先知道 `TenantView` 恰好定义在哪个 service 里。

**这不是 `application/dto.py` 那一档。** 那一层的触发点是出现第二个调用入口（定时任务、CLI、
消息消费者要复用同一个用例），现在只有 HTTP 一条路。

对外契约在 `api/v1/schemas/`，请求体的 `to_*()` 和响应体的 `from_*()` 负责和这里接起来。
**用例不返回 schema**，否则 v2 会被迫沿用 v1 的字段名。

一个类一个文件。包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。
"""

from app.modules.tenant.dto.package_menu_selection import PackageMenuSelection
from app.modules.tenant.dto.tenant_choices import TenantChoices
from app.modules.tenant.dto.tenant_creation import TenantCreation
from app.modules.tenant.dto.tenant_draft import TenantDraft
from app.modules.tenant.dto.tenant_option import TenantOption
from app.modules.tenant.dto.tenant_package_draft import TenantPackageDraft
from app.modules.tenant.dto.tenant_package_option import TenantPackageOption
from app.modules.tenant.dto.tenant_package_view import TenantPackageView
from app.modules.tenant.dto.tenant_view import TenantView

__all__ = [
    "PackageMenuSelection",
    "TenantChoices",
    "TenantCreation",
    "TenantDraft",
    "TenantOption",
    "TenantPackageDraft",
    "TenantPackageOption",
    "TenantPackageView",
    "TenantView",
]
