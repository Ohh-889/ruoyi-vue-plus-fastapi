"""auth 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.modules.auth.api.v1.routes import router
from app.modules.auth.exceptions import AUTH_ERROR_MAPPINGS
from app.modules.manifest import ModuleManifest

MANIFEST = ModuleManifest(
    name="auth",
    v1_router=router,
    error_mappings=AUTH_ERROR_MAPPINGS,
)
