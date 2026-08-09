"""smscode 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.modules.manifest import ModuleManifest
from app.modules.smscode.exceptions import SMS_CODE_ERROR_MAPPINGS

# 没有 HTTP 面：短信验证码由 auth 和 user 在自己的用例里调用。
MANIFEST = ModuleManifest(
    name="smscode",
    error_mappings=SMS_CODE_ERROR_MAPPINGS,
)
