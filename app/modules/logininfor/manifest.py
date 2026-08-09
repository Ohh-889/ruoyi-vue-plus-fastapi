"""logininfor 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.modules.logininfor.api.v1.routes import router
from app.modules.logininfor.exceptions import LOGIN_INFO_ERROR_MAPPINGS
from app.modules.manifest import ModuleManifest

MANIFEST = ModuleManifest(
    name="logininfor",
    v1_router=router,
    error_mappings=LOGIN_INFO_ERROR_MAPPINGS,
)
