"""测试用的 RSA 密钥对。

不把密钥固定成常量写死在文件里：仓库里躺着一段 PEM，早晚会有人直接拷进 .env。
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


@dataclass(frozen=True, slots=True)
class KeyPair:
    private: rsa.RSAPrivateKey
    public: rsa.RSAPublicKey
    private_pem: str
    public_pem: str


@lru_cache(maxsize=1)
def app_key_pair() -> KeyPair:
    """应用自己那对密钥，根 conftest 在导入 app 之前把私钥灌进环境变量。

    2048 位密钥现生成要几百毫秒，整个会话共用一对。
    """
    return generate_key_pair()


def generate_key_pair() -> KeyPair:
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = private.public_key()
    return KeyPair(
        private=private,
        public=public,
        private_pem=private.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode(),
        public_pem=public.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode(),
    )
