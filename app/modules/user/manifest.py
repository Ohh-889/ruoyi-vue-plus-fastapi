"""user 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.modules.manifest import ModuleManifest
from app.modules.user.api.v1.routes import router
from app.modules.user.exceptions import USER_ERROR_MAPPINGS

MANIFEST = ModuleManifest(
    name="user",
    v1_router=router,
    error_mappings=USER_ERROR_MAPPINGS,
)
