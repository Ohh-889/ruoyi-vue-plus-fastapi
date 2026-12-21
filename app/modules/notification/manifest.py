"""notification 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.config import Settings
from app.modules.manifest import ModuleManifest
from app.modules.notification.api.v1.routes import router
from app.modules.notification.exceptions import NOTIFICATION_ERROR_MAPPINGS


def _notification_enabled(settings: Settings) -> bool:
    """写接口和后台任务共用雪花发号器，关闭通知时两者都不能用。"""
    return settings.notify_enabled


MANIFEST = ModuleManifest(
    name="notification",
    v1_router=router,
    error_mappings=NOTIFICATION_ERROR_MAPPINGS,
    router_enabled=_notification_enabled,
)
