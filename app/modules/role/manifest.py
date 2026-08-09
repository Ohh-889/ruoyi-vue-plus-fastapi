"""role 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.modules.manifest import ModuleManifest
from app.modules.role.api.v1.routes import router
from app.modules.role.exceptions import ROLE_ERROR_MAPPINGS

MANIFEST = ModuleManifest(
    name="role",
    v1_router=router,
    error_mappings=ROLE_ERROR_MAPPINGS,
)
