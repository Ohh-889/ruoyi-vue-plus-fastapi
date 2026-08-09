"""notification 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.modules.manifest import ModuleManifest
from app.modules.notification.api.v1.routes import router
from app.modules.notification.exceptions import NOTIFICATION_ERROR_MAPPINGS

MANIFEST = ModuleManifest(
    name="notification",
    v1_router=router,
    error_mappings=NOTIFICATION_ERROR_MAPPINGS,
)
