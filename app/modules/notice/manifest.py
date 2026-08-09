"""notice 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.modules.manifest import ModuleManifest
from app.modules.notice.api.v1.routes import router
from app.modules.notice.exceptions import NOTICE_ERROR_MAPPINGS

MANIFEST = ModuleManifest(
    name="notice",
    v1_router=router,
    error_mappings=NOTICE_ERROR_MAPPINGS,
)
