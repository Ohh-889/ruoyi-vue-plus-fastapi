import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from app.core.crypto.envelope import (
    MalformedEncryptedPayload,
    load_private_key,
    load_public_key,
    seal,
    unseal,
)
from tests.crypto_keys import KeyPair, generate_key_pair


def test_sealed_payload_round_trips(key_pair: KeyPair) -> None:
    sealed_key, body = seal(b'{"username":"admin"}', key_pair.public)

    assert unseal(sealed_key, body, key_pair.private) == b'{"username":"admin"}'


def test_same_plaintext_seals_to_different_ciphertext(key_pair: KeyPair) -> None:
    """每次都换 AES 密钥和 nonce，密文不能是明文的稳定映射。

    RuoYi 用的 AES/ECB 过不了这条：同一个手机号在密文里永远长得一样。
    """
    _, first = seal(b"13800138000", key_pair.public)
    _, second = seal(b"13800138000", key_pair.public)

    assert first != second


def test_tampered_ciphertext_is_rejected(key_pair: KeyPair) -> None:
    """GCM 的完整性校验：改一个字节就该解不开，而不是解出一段垃圾。"""
    sealed_key, body = seal(b'{"amount":1}', key_pair.public)
    tampered = body[:-2] + (b"A" if body[-2:-1] != b"A" else b"B") + body[-1:]

    with pytest.raises(MalformedEncryptedPayload):
        unseal(sealed_key, tampered, key_pair.private)


def test_payload_sealed_for_another_key_is_rejected(key_pair: KeyPair) -> None:
    other = generate_key_pair()
    sealed_key, body = seal(b"{}", other.public)

    with pytest.raises(MalformedEncryptedPayload):
        unseal(sealed_key, body, key_pair.private)


def test_invalid_base64_is_rejected(key_pair: KeyPair) -> None:
    sealed_key, _ = seal(b"{}", key_pair.public)

    with pytest.raises(MalformedEncryptedPayload):
        unseal(sealed_key, b"not base64 at all!!", key_pair.private)


def test_truncated_body_is_rejected(key_pair: KeyPair) -> None:
    """短到装不下 nonce 的 body 不能把解密逻辑打崩。"""
    sealed_key, _ = seal(b"{}", key_pair.public)

    with pytest.raises(MalformedEncryptedPayload):
        unseal(sealed_key, b"", key_pair.private)


def test_pem_with_escaped_newlines_loads(key_pair: KeyPair) -> None:
    """.env 里 PEM 的换行只能写成字面量 \\n。"""
    escaped = key_pair.private_pem.replace("\n", "\\n")

    assert isinstance(load_private_key(escaped), rsa.RSAPrivateKey)


def test_non_rsa_key_is_rejected() -> None:
    """曲线密钥能被 PEM 解析出来，但这里用不了，要在载入时就说清楚。"""
    ec_pem = _ec_public_pem()

    with pytest.raises(ValueError, match="RSA 公钥"):
        load_public_key(ec_pem)


def _ec_public_pem() -> str:
    public = ec.generate_private_key(ec.SECP256R1()).public_key()
    pem = public.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return pem.decode()
