"""operlog 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.modules.manifest import ModuleManifest
from app.modules.operlog.api.v1.routes import router
from app.modules.operlog.exceptions import OPER_LOG_ERROR_MAPPINGS

MANIFEST = ModuleManifest(
    name="operlog",
    v1_router=router,
    error_mappings=OPER_LOG_ERROR_MAPPINGS,
)
