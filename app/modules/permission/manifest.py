"""permission 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.modules.manifest import ModuleManifest
from app.modules.permission.exceptions import PERMISSION_ERROR_MAPPINGS

# 没有 HTTP 面：授权计算被 auth 签发令牌时调用，校验侧在 auth/dependencies.py。
MANIFEST = ModuleManifest(
    name="permission",
    error_mappings=PERMISSION_ERROR_MAPPINGS,
)
