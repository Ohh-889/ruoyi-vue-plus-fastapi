"""message 模块的装配清单。只有组装根读它，见 app/modules/manifest.py。"""

from __future__ import annotations

from app.modules.manifest import ModuleManifest
from app.modules.message.exceptions import MESSAGE_ERROR_MAPPINGS

# 没有 HTTP 面：上行命令走 WebSocket / SSE，由 dependencies.py 登记进实时消息的路由表。
MANIFEST = ModuleManifest(
    name="message",
    error_mappings=MESSAGE_ERROR_MAPPINGS,
)
