"""emailcode 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.modules.emailcode.exceptions import EMAIL_CODE_ERROR_MAPPINGS
from app.modules.manifest import ModuleManifest

# 没有 HTTP 面：发信验证码由 auth 和 user 在自己的用例里调用。
MANIFEST = ModuleManifest(
    name="emailcode",
    error_mappings=EMAIL_CODE_ERROR_MAPPINGS,
)
