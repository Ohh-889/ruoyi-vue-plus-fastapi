import bcrypt
import pytest

from app.core.security import (
    MAX_PASSWORD_BYTES,
    PasswordTooLong,
    dummy_verify,
    hash_password,
    verify_password,
)


def test_a_password_verifies_against_its_own_hash() -> None:
    hashed = hash_password("s3cret")

    assert verify_password("s3cret", hashed)


def test_a_wrong_password_does_not_verify() -> None:
    assert not verify_password("wrong", hash_password("s3cret"))


def test_the_same_password_hashes_differently_every_time() -> None:
    """盐是每次现生成的。两次一样说明盐固定了，一张彩虹表就能把全表撞开。"""
    assert hash_password("s3cret") != hash_password("s3cret")


def test_ruoyi_hashes_still_verify() -> None:
    """hutool 写出来的是 $2a$，换 argon2 就得让存量用户全体改密码，所以这条是选型依据。"""
    hutool_format = bcrypt.hashpw(b"admin123", bcrypt.gensalt(rounds=10, prefix=b"2a")).decode()

    assert hutool_format.startswith("$2a$")
    assert verify_password("admin123", hutool_format)


def test_an_empty_hash_is_a_mismatch_not_a_crash() -> None:
    """password 列默认空串。从没设过密码的账号来登录应该是"密码错误"，不是 500。"""
    assert not verify_password("anything", "")


def test_a_malformed_hash_is_a_mismatch_not_a_crash() -> None:
    assert not verify_password("anything", "not-a-bcrypt-hash")


def test_hashing_rejects_passwords_over_the_bcrypt_limit() -> None:
    """bcrypt 5.0 对超长直接抛 ValueError，不拦的话 25 个汉字的密码会让注册接口 500。"""
    with pytest.raises(PasswordTooLong):
        hash_password("汉" * 25)


def test_the_byte_limit_is_counted_in_bytes_not_characters() -> None:
    assert len(("汉" * 24).encode()) == MAX_PASSWORD_BYTES
    hash_password("汉" * 24)


def test_verifying_an_over_long_password_fails_quietly() -> None:
    """没有哈希会是超长密码生成的，所以对不上就够了，不用把长度问题告诉登录方。"""
    assert not verify_password("a" * (MAX_PASSWORD_BYTES + 1), hash_password("a" * 10))


def test_dummy_verify_runs_a_real_comparison() -> None:
    """只要不抛异常就算数：它存在的意义是消耗掉和真实校验相同的时间。"""
    dummy_verify()
