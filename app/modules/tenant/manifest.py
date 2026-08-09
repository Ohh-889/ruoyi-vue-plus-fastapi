"""tenant 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.config import Settings
from app.modules.manifest import ModuleManifest
from app.modules.tenant.api.v1.routes import router
from app.modules.tenant.exceptions import TENANT_ERROR_MAPPINGS


def _tenant_enabled(settings: Settings) -> bool:
    """租户管理只在多租户部署下存在。

    对齐 RuoYi 那个 `@ConditionalOnProperty(value = "tenant.enable", havingValue = "true")`。
    单租户部署里所有数据都在默认租户下，摆出一套建租户、切租户的接口只会让人以为隔离已经
    生效了。

    只挡路由：`TENANT_ERROR_MAPPINGS` 照常登记，租户的领域异常仍然可能从别的代码路径抛出来。
    """
    return settings.tenant_enabled


MANIFEST = ModuleManifest(
    name="tenant",
    v1_router=router,
    error_mappings=TENANT_ERROR_MAPPINGS,
    router_enabled=_tenant_enabled,
)
