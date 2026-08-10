"""oss 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.modules.manifest import ModuleManifest
from app.modules.oss.api.v1.routes import router
from app.modules.oss.exceptions import OSS_MODULE_ERROR_MAPPINGS

MANIFEST = ModuleManifest(
    name="oss",
    v1_router=router,
    error_mappings=OSS_MODULE_ERROR_MAPPINGS,
)
