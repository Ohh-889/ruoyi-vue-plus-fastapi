"""测试用的字段加密密钥。

每次随机生成，不在仓库里留固定密钥 —— 那种东西早晚会被拷进 .env。
"""

from __future__ import annotations

import os
from base64 import b64encode
from collections.abc import Mapping

from app.core.fieldcrypt import KEY_BYTES, Keyring


def random_key_bytes() -> bytes:
    return os.urandom(KEY_BYTES)


def random_key() -> str:
    """base64 形式，配置里就是这么写的。"""
    return b64encode(random_key_bytes()).decode()


def make_keyring(
    keys: Mapping[str, bytes] | None = None,
    *,
    active: str = "k1",
    index_key: bytes | None = None,
) -> Keyring:
    return Keyring(
        keys=dict(keys) if keys is not None else {"k1": random_key_bytes()},
        active=active,
        index_key=index_key if index_key is not None else random_key_bytes(),
    )
