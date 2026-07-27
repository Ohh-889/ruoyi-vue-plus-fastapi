"""字段落库加解密：值写进存储前加密，读出来后解密。

和 app/core/crypto.py 是两件事。那边保护传输过程，密钥和前端共享、一次请求一换；这边
保护落盘的数据，密钥只有服务端有、要能轮换、换完旧密文还得解得开。

密文里带着密钥 id，所以轮换不需要停机重刷全表：新数据用新密钥写，旧数据照样解得开。
反过来说，**用过的密钥 id 永远不能从配置里删** —— 删掉那部分数据就再也打不开了。

nonce 每次随机，同一个手机号两次加密结果不同。这挡住了"密文一样就是同一个人"的推断，
代价是加密列没法直接做 WHERE 等值查询。要查就在旁边配一列 blind index（见 blind_index）。

这个模块不 import 框架、不碰存储，密钥由调用方传进来。
"""

from __future__ import annotations

import hmac
import os
import re
from base64 import b64decode, b64encode
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from types import MappingProxyType

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import get_settings

# 密文长这样：enc:v1:<密钥id>:<base64(nonce‖密文‖tag)>
CIPHER_PREFIX = "enc"
SCHEME = "v1"

# AES-256 和 HMAC-SHA256 都用 32 字节密钥
KEY_BYTES = 32
NONCE_BYTES = 12

# 密钥 id 会进密文，不能带上分隔符
_KEY_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


class FieldCryptError(Exception):
    """字段加解密的异常基类。

    这一族全都是服务端自己的问题（密钥配错、数据被改过），不是调用方传错了什么，
    所以对外一律是 500。
    """


class UnknownKeyId(FieldCryptError):
    """密文引用的密钥不在密钥环里。

    多半是轮换时把旧密钥从配置里删掉了。这些行现在解不开，找回旧密钥是唯一的办法。
    """


class MalformedCiphertext(FieldCryptError):
    """密文格式不对，或者 GCM 校验没过（数据被改动过）。"""


@dataclass(frozen=True, slots=True)
class Keyring:
    """一组可用的密钥，外加当前用来写入的那个。

    keys 里放所有历史密钥，少一个就有一批数据解不开；active 只影响新写入的数据。
    """

    keys: Mapping[str, bytes]
    active: str
    # blind index 用的 HMAC 密钥。和上面那组分开：它换一次，所有索引列都要重算，
    # 而数据密钥轮换不影响索引。
    index_key: bytes

    @property
    def active_key(self) -> bytes:
        return self.keys[self.active]

    @classmethod
    def parse(cls, keys: str, active: str, index_key: str) -> Keyring:
        """从配置里的字符串建密钥环，格式 `id1:base64密钥,id2:base64密钥`。

        任何一处不对都在这里抛 ValueError，让应用启动不起来。密钥配错在运行时的表现是
        一批数据写进去解不出来，等发现时已经写进生产库了。
        """
        parsed: dict[str, bytes] = {}
        for entry in keys.split(","):
            entry = entry.strip()
            if not entry:
                continue
            key_id, _, material = entry.partition(":")
            if not _KEY_ID_PATTERN.match(key_id):
                raise ValueError(f"密钥 id {key_id!r} 只能用字母、数字、下划线和减号")
            if key_id in parsed:
                raise ValueError(f"密钥 id {key_id!r} 配了两遍")
            parsed[key_id] = _decode_key(material, f"密钥 {key_id}")

        if not parsed:
            raise ValueError("没有配置任何字段加密密钥")
        if active not in parsed:
            raise ValueError(f"写入密钥 {active!r} 不在密钥列表 {sorted(parsed)} 里")

        return cls(
            keys=MappingProxyType(parsed),
            active=active,
            index_key=_decode_key(index_key, "blind index 密钥"),
        )


def encrypt(value: str, keyring: Keyring) -> str:
    """加密一个值，结果里带上了用的是哪个密钥。"""
    nonce = os.urandom(NONCE_BYTES)
    sealed = AESGCM(keyring.active_key).encrypt(nonce, value.encode(), None)
    payload = b64encode(nonce + sealed).decode()
    return f"{CIPHER_PREFIX}:{SCHEME}:{keyring.active}:{payload}"


def decrypt(value: str, keyring: Keyring) -> str:
    """解密，按密文里记的密钥 id 取密钥。"""
    parts = value.split(":", 3)
    if len(parts) != 4 or parts[0] != CIPHER_PREFIX:
        raise MalformedCiphertext(f"不是密文：{value[:16]!r}…")

    _, scheme, key_id, payload = parts
    if scheme != SCHEME:
        raise MalformedCiphertext(f"不认识的密文版本 {scheme!r}")

    key = keyring.keys.get(key_id)
    if key is None:
        raise UnknownKeyId(f"密文用的密钥 {key_id!r} 不在密钥环里，现有 {sorted(keyring.keys)}")

    try:
        raw = b64decode(payload, validate=True)
        return AESGCM(key).decrypt(raw[:NONCE_BYTES], raw[NONCE_BYTES:], None).decode()
    except (ValueError, TypeError, InvalidTag) as exc:
        raise MalformedCiphertext(f"{type(exc).__name__}: {exc}") from exc


def is_encrypted(value: str) -> bool:
    """这个值是不是本模块写出去的密文。用来分辨加密之前留下的存量明文。"""
    return value.startswith(f"{CIPHER_PREFIX}:")


def blind_index(value: str, keyring: Keyring) -> str:
    """算等值查询用的索引值，64 个十六进制字符。

    HMAC 而不是裸 SHA256：裸哈希能被彩虹表和穷举反推（手机号一共就那么多个），
    加了密钥的话，攻击者只拿到库、拿不到密钥就算不出来。

    **只支持等值查询**，前缀匹配、范围查询、排序都做不了，那是这个方案的固有限制。
    调用方要保证写入和查询用的是同一种归一化形式（大小写、空格、区号），否则同一个人
    会算出两个不同的索引值 —— 这个模块不替业务决定怎么归一。
    """
    return hmac.new(keyring.index_key, value.encode(), sha256).hexdigest()


_keyring: Keyring | None = None


def get_keyring() -> Keyring:
    """惰性建密钥环。没配密钥就抛，不给一个用不了的空对象。"""
    global _keyring
    if _keyring is None:
        settings = get_settings()
        if not settings.field_crypto_keys:
            raise RuntimeError("用到了字段加密，但没有配置 FIELD_CRYPTO_KEYS")
        _keyring = Keyring.parse(
            settings.field_crypto_keys,
            settings.field_crypto_active_key,
            settings.field_crypto_index_key,
        )
    return _keyring


def set_keyring(keyring: Keyring | None) -> None:
    """替换密钥环，传 None 重置。给测试和轮换演练用。"""
    global _keyring
    _keyring = keyring


def _decode_key(material: str, what: str) -> bytes:
    try:
        raw = b64decode(material.strip(), validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{what}不是合法的 base64") from exc
    if len(raw) != KEY_BYTES:
        raise ValueError(f"{what}解出来是 {len(raw)} 字节，要求 {KEY_BYTES} 字节")
    return raw
