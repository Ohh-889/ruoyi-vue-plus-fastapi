import pytest

from app.core.fieldcrypt import (
    Keyring,
    MalformedCiphertext,
    UnknownKeyId,
    blind_index,
    decrypt,
    encrypt,
    is_encrypted,
)
from tests.field_keys import make_keyring, random_key, random_key_bytes


def test_value_round_trips(keyring: Keyring) -> None:
    sealed = encrypt("13800138000", keyring)

    assert decrypt(sealed, keyring) == "13800138000"


def test_ciphertext_records_which_key_wrote_it(keyring: Keyring) -> None:
    assert encrypt("x", keyring).startswith("enc:v1:k1:")


def test_same_value_encrypts_differently_each_time(keyring: Keyring) -> None:
    """密文不能是明文的稳定映射，否则同一个手机号在库里一眼就能认出来。"""
    assert encrypt("13800138000", keyring) != encrypt("13800138000", keyring)


def test_rotated_key_still_reads_old_rows(keyring: Keyring) -> None:
    """轮换只换写入密钥，旧密文靠密文里记的 id 照样解得开。"""
    old = encrypt("旧数据", keyring)
    rotated = make_keyring(active="k2", keys={"k1": keyring.keys["k1"], "k2": random_key_bytes()})

    assert decrypt(old, rotated) == "旧数据"
    assert encrypt("新数据", rotated).startswith("enc:v1:k2:")


def test_dropping_a_used_key_makes_rows_unreadable(keyring: Keyring) -> None:
    """把旧密钥从配置里删掉的后果要报得清清楚楚，不能是一句解密失败。"""
    sealed = encrypt("x", keyring)
    without_k1 = make_keyring(active="k2", keys={"k2": random_key_bytes()})

    with pytest.raises(UnknownKeyId, match="k1"):
        decrypt(sealed, without_k1)


def test_tampered_ciphertext_is_rejected(keyring: Keyring) -> None:
    sealed = encrypt("1000.00", keyring)

    with pytest.raises(MalformedCiphertext):
        decrypt(sealed[:-4] + "AAAA", keyring)


def test_plaintext_is_not_mistaken_for_ciphertext(keyring: Keyring) -> None:
    assert not is_encrypted("13800138000")

    with pytest.raises(MalformedCiphertext):
        decrypt("13800138000", keyring)


def test_unknown_scheme_is_rejected(keyring: Keyring) -> None:
    """以后换算法时，旧代码碰到新密文要说不认识，而不是当成损坏数据。"""
    sealed = encrypt("x", keyring).replace("enc:v1:", "enc:v9:", 1)

    with pytest.raises(MalformedCiphertext, match="版本"):
        decrypt(sealed, keyring)


def test_blind_index_is_stable(keyring: Keyring) -> None:
    """等值查询能成立全靠这条：同一个值每次都算出同一个索引。"""
    assert blind_index("13800138000", keyring) == blind_index("13800138000", keyring)
    assert blind_index("13800138000", keyring) != blind_index("13800138001", keyring)


def test_blind_index_depends_on_the_key(keyring: Keyring) -> None:
    """裸哈希能被穷举反推，带密钥的才不行。换了密钥索引就该全变。"""
    other = make_keyring(index_key=random_key_bytes())

    assert blind_index("13800138000", keyring) != blind_index("13800138000", other)


def test_blind_index_is_not_affected_by_data_key_rotation(keyring: Keyring) -> None:
    """两组密钥是分开的：轮换数据密钥不该让所有索引列失效。"""
    rotated = make_keyring(
        active="k2", keys={"k2": random_key_bytes()}, index_key=keyring.index_key
    )

    assert blind_index("13800138000", rotated) == blind_index("13800138000", keyring)


class TestKeyringParse:
    """密钥配错要在启动时炸。运行时才发现的话，一批解不开的数据已经写进生产库了。"""

    def test_parses_multiple_keys(self) -> None:
        keyring = Keyring.parse(f"k1:{random_key()},k2:{random_key()}", "k2", random_key())

        assert sorted(keyring.keys) == ["k1", "k2"]
        assert keyring.active == "k2"

    def test_rejects_active_key_not_in_the_list(self) -> None:
        with pytest.raises(ValueError, match="不在密钥列表"):
            Keyring.parse(f"k1:{random_key()}", "k9", random_key())

    def test_rejects_duplicate_key_id(self) -> None:
        with pytest.raises(ValueError, match="配了两遍"):
            Keyring.parse(f"k1:{random_key()},k1:{random_key()}", "k1", random_key())

    def test_rejects_wrong_key_length(self) -> None:
        with pytest.raises(ValueError, match="32 字节"):
            Keyring.parse("k1:c2hvcnQ=", "k1", random_key())

    def test_rejects_non_base64_key(self) -> None:
        with pytest.raises(ValueError, match="base64"):
            Keyring.parse("k1:这不是base64", "k1", random_key())

    def test_rejects_empty_configuration(self) -> None:
        with pytest.raises(ValueError, match="没有配置"):
            Keyring.parse("", "k1", random_key())

    def test_rejects_key_id_with_separator(self) -> None:
        """id 会被拼进密文，带上分隔符会让密文解析错位。"""
        with pytest.raises(ValueError, match="密钥 id"):
            Keyring.parse(f"k 1:{random_key()}", "k 1", random_key())
