"""cache 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.modules.cache.api.v1.routes import router
from app.modules.manifest import ModuleManifest

MANIFEST = ModuleManifest(
    name="cache",
    v1_router=router,
)
