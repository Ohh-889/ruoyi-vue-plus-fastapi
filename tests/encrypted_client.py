"""给标了 @api_encrypt 的接口发请求。

走的是真正的 seal()，所以这些用例连带覆盖了报文格式：换个加密实现、改错 nonce 长度，
登录的用例会一起红。
"""

from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient
from httpx import Response

from app.config import get_settings
from app.core.crypto import seal
from tests.crypto_keys import app_key_pair


def post_encrypted(client: TestClient, url: str, body: dict[str, Any]) -> Response:
    sealed_key, sealed_body = seal(json.dumps(body).encode(), app_key_pair().public)

    return client.post(
        url,
        content=sealed_body,
        headers={get_settings().api_crypto_header: sealed_key, "Content-Type": "text/plain"},
    )
