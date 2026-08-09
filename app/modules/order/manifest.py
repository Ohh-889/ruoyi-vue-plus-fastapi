"""order 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.modules.manifest import ModuleManifest
from app.modules.order.api.errors import ORDER_ERROR_MAPPINGS
from app.modules.order.api.v1.routes import router

MANIFEST = ModuleManifest(
    name="order",
    v1_router=router,
    error_mappings=ORDER_ERROR_MAPPINGS,
)
