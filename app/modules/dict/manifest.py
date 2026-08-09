"""dict 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.modules.dict.api.v1.routes import router
from app.modules.dict.exceptions import DICT_ERROR_MAPPINGS
from app.modules.manifest import ModuleManifest

MANIFEST = ModuleManifest(
    name="dict",
    v1_router=router,
    error_mappings=DICT_ERROR_MAPPINGS,
)
