"""接口传输加解密的信封：RSA 包住一次性 AES 密钥，AES-GCM 包住 body。

分两层是因为非对称算法有明文长度上限而且慢，只能拿来传密钥；body 的大小不设上限，
必须走对称算法。

用 GCM 不用 ECB/CBC：GCM 自带完整性校验，密文被改一个 bit 解密就直接失败。ECB 还会让
相同明文出相同密文，同一个手机号在密文里长得一模一样。

不支持 SM2/SM4。Python 侧的国密库维护状况都不理想，没有等保硬性要求就不引；真要加，
在这里补一组函数，上层一行不用改。

这个模块只做加解密：不 import 框架、不读配置，密钥由调用方传进来，所以单测里随便调。
"""

from __future__ import annotations

import os
from base64 import b64decode, b64encode

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# AES-256
AES_KEY_BYTES = 32
# GCM 的标准 nonce 长度，换成别的会走 GHASH 的慢路径，没有任何好处
NONCE_BYTES = 12

# OAEP 而不是 PKCS#1 v1.5：后者有 Bleichenbacher padding oracle，而我们的解密失败
# 一定会以某种形式反馈给调用方
_OAEP = padding.OAEP(
    mgf=padding.MGF1(algorithm=hashes.SHA256()),
    algorithm=hashes.SHA256(),
    label=None,
)


class CryptoError(Exception):
    """接口传输加解密的异常基类。"""


class EncryptedPayloadRequired(CryptoError):
    """接口声明了只收密文，请求却没带密钥头。"""


class MalformedEncryptedPayload(CryptoError):
    """密钥头或 body 解不开。

    base64 不合法、RSA 解不出、GCM 校验没过，对客户端都是同一件事："你发来的密文有问题"。
    分开告诉它没有意义，还会把服务端用的算法细节透出去。真实原因只进日志。
    """


def load_private_key(pem: str) -> rsa.RSAPrivateKey:
    """载入用来解请求的 RSA 私钥。"""
    key = serialization.load_pem_private_key(_normalize(pem), password=None)
    if not isinstance(key, rsa.RSAPrivateKey):
        raise ValueError(f"接口传输加密只支持 RSA 私钥，拿到的是 {type(key).__name__}")
    return key


def load_public_key(pem: str) -> rsa.RSAPublicKey:
    """载入用来加密响应的 RSA 公钥（客户端持有配对的私钥）。"""
    key = serialization.load_pem_public_key(_normalize(pem))
    if not isinstance(key, rsa.RSAPublicKey):
        raise ValueError(f"接口传输加密只支持 RSA 公钥，拿到的是 {type(key).__name__}")
    return key


def seal(plaintext: bytes, public_key: rsa.RSAPublicKey) -> tuple[str, bytes]:
    """加密，返回（放进密钥头的密文密钥, 放进 body 的密文）。

    每次都生成新的 AES 密钥和 nonce，所以同一份明文两次加密的结果不同。
    """
    aes_key = os.urandom(AES_KEY_BYTES)
    nonce = os.urandom(NONCE_BYTES)
    ciphertext = AESGCM(aes_key).encrypt(nonce, plaintext, None)

    sealed_key = b64encode(public_key.encrypt(aes_key, _OAEP)).decode()
    return sealed_key, b64encode(nonce + ciphertext)


def unseal(sealed_key: str, body: bytes, private_key: rsa.RSAPrivateKey) -> bytes:
    """解密，任何一步出问题都抛 MalformedEncryptedPayload。"""
    try:
        aes_key = private_key.decrypt(b64decode(sealed_key, validate=True), _OAEP)
        raw = b64decode(body, validate=True)
        return AESGCM(aes_key).decrypt(raw[:NONCE_BYTES], raw[NONCE_BYTES:], None)
    except (ValueError, TypeError, InvalidTag) as exc:
        # 原始异常带算法和长度信息，留给日志，不进对外文案
        raise MalformedEncryptedPayload(f"{type(exc).__name__}: {exc}") from exc


def _normalize(pem: str) -> bytes:
    """还原 .env 里被写成字面量 \\n 的换行。

    PEM 是多行的，装进环境变量只能这么写。不还原的话 cryptography 只会说
    "Could not deserialize key data"，对着配置文件是看不出问题在哪的。
    """
    return pem.strip().replace("\\n", "\n").encode()
