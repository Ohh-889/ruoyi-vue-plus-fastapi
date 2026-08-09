"""config 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.modules.config.api.v1.routes import router
from app.modules.config.exceptions import CONFIG_ERROR_MAPPINGS
from app.modules.manifest import ModuleManifest

MANIFEST = ModuleManifest(
    name="config",
    v1_router=router,
    error_mappings=CONFIG_ERROR_MAPPINGS,
)
