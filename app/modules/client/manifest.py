"""client 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.modules.client.api.v1.routes import router
from app.modules.client.exceptions import CLIENT_ERROR_MAPPINGS
from app.modules.manifest import ModuleManifest

MANIFEST = ModuleManifest(
    name="client",
    v1_router=router,
    error_mappings=CLIENT_ERROR_MAPPINGS,
)
