import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.fieldcrypt import Keyring, blind_index, decrypt, is_encrypted, set_keyring
from app.infra.db.types import PlaintextInEncryptedColumn, register_blind_index_sync
from tests.field_keys import make_keyring, random_key_bytes

from .conftest import LegacyUser, User, insert_raw, raw_column


def test_value_round_trips_through_the_database(session: Session) -> None:
    session.add(User(id=1, username="ohh", phone="13800138000"))
    session.commit()
    session.expunge_all()

    assert session.get(User, 1).phone == "13800138000"


def test_database_actually_stores_ciphertext(session: Session, keyring: Keyring) -> None:
    """这条是这套东西唯一的意义所在：拖走库文件的人看不到手机号。"""
    session.add(User(id=1, username="ohh", phone="13800138000"))
    session.commit()

    stored = raw_column(session, "sys_user", "phone", 1)
    assert is_encrypted(stored)
    assert "13800138000" not in stored
    assert decrypt(stored, keyring) == "13800138000"


def test_two_rows_with_the_same_phone_store_different_ciphertext(session: Session) -> None:
    """密文相同就等于泄漏了"这两行是同一个人"。"""
    session.add_all(
        [
            User(id=1, username="a", phone="13800138000"),
            User(id=2, username="b", phone="13800138000"),
        ]
    )
    session.commit()

    assert raw_column(session, "sys_user", "phone", 1) != raw_column(
        session, "sys_user", "phone", 2
    )


def test_none_stays_none(session: Session) -> None:
    session.add(User(id=1, username="ohh", phone=None))
    session.commit()
    session.expunge_all()

    assert session.get(User, 1).phone is None


def test_rows_written_before_rotation_are_still_readable(
    session: Session, keyring: Keyring
) -> None:
    """轮换后旧行照样读得出来，不需要停机重刷全表。"""
    session.add(User(id=1, username="ohh", phone="13800138000"))
    session.commit()
    session.expunge_all()

    set_keyring(
        make_keyring(
            active="k2",
            keys={"k1": keyring.keys["k1"], "k2": random_key_bytes()},
            index_key=keyring.index_key,
        )
    )

    assert session.get(User, 1).phone == "13800138000"


class TestBlindIndex:
    def test_encrypted_column_can_be_queried_through_the_index(self, session: Session) -> None:
        """加密列本身没法 WHERE 等值查，这就是索引列存在的理由。"""
        session.add(User(id=1, username="ohh", phone="13800138000"))
        session.add(User(id=2, username="other", phone="13900139000"))
        session.commit()

        found = session.scalars(select(User).where(User.phone_index == "13800138000")).one()

        assert found.username == "ohh"
        assert found.phone == "13800138000"

    def test_index_column_stores_the_hmac(self, session: Session, keyring: Keyring) -> None:
        session.add(User(id=1, username="ohh", phone="13800138000"))
        session.commit()

        stored = raw_column(session, "sys_user", "phone_index", 1)
        assert stored == blind_index("13800138000", keyring)
        assert "13800138000" not in stored

    def test_reading_the_index_gives_back_the_hmac(self, session: Session) -> None:
        """索引是单向的，原文只能从配套的加密列取。"""
        session.add(User(id=1, username="ohh", phone="13800138000"))
        session.commit()
        session.expunge_all()

        assert session.get(User, 1).phone_index != "13800138000"


class TestBlindIndexSync:
    """索引列跟着源列自动走。这些都是不装监听器时不会报错、只会查不到人的场景。"""

    def test_index_is_filled_without_being_assigned(self, session: Session) -> None:
        session.add(User(id=1, username="ohh", phone="13800138000"))
        session.commit()

        found = session.scalars(select(User).where(User.phone_index == "13800138000")).one()

        assert found.id == 1

    def test_index_follows_the_source_on_update(self, session: Session) -> None:
        """改手机号忘了改索引，是这套东西最容易出的事故：新号查不到，旧号还查得到。"""
        session.add(User(id=1, username="ohh", phone="13800138000"))
        session.commit()

        session.get(User, 1).phone = "13900139000"
        session.commit()

        assert session.scalars(select(User).where(User.phone_index == "13900139000")).one().id == 1
        assert (
            session.scalars(select(User).where(User.phone_index == "13800138000")).one_or_none()
            is None
        )

    def test_unrelated_update_does_not_touch_the_index_column(
        self, session: Session, executed_sql: list[str]
    ) -> None:
        """源列没动就别碰索引列，否则改个用户名都要白带一列进 UPDATE。"""
        session.add(User(id=1, username="ohh", phone="13800138000"))
        session.commit()
        executed_sql.clear()

        session.get(User, 1).username = "renamed"
        session.commit()

        updates = [sql for sql in executed_sql if sql.lstrip().upper().startswith("UPDATE")]
        assert updates
        assert all("phone_index" not in sql for sql in updates)
        assert session.scalars(select(User).where(User.phone_index == "13800138000")).one().id == 1

    def test_bulk_update_does_not_sync_the_index(self, session: Session) -> None:
        """已知缺口，钉在这里防止有人以为它管用。

        监听器挂在 ORM 的 flush 上，`update()` 这种直接发 SQL 的写法根本不经过它，
        索引会停在旧值上。要么走 ORM 改对象，要么自己同时更新两列。
        """
        session.add(User(id=1, username="ohh", phone="13800138000"))
        session.commit()

        session.execute(update(User).where(User.id == 1).values(phone="13900139000"))
        session.commit()
        session.expunge_all()

        assert session.get(User, 1).phone == "13900139000"
        assert (
            session.scalars(select(User).where(User.phone_index == "13900139000")).one_or_none()
            is None
        )

    def test_source_wins_over_a_manual_assignment(self, session: Session) -> None:
        """索引列只有一个真相来源，手工塞进去的值会被源列盖掉。"""
        session.add(User(id=1, username="ohh", phone="13800138000", phone_index="别的号"))
        session.commit()

        assert session.scalars(select(User).where(User.phone_index == "13800138000")).one().id == 1

    def test_empty_source_leaves_the_index_empty(self, session: Session) -> None:
        session.add(User(id=1, username="ohh"))
        session.commit()

        assert raw_column(session, "sys_user", "phone_index", 1) is None

    def test_registering_twice_does_not_sync_twice(self, session: Session) -> None:
        """启动路径可能被调多次（多个 sessionmaker、测试重复建 app），要幂等。"""
        register_blind_index_sync()
        register_blind_index_sync()

        session.add(User(id=1, username="ohh", phone="13800138000"))
        session.commit()

        assert session.scalars(select(User).where(User.phone_index == "13800138000")).one().id == 1


class TestPlaintextRows:
    """加密之前留下的存量数据怎么处理。"""

    def test_plaintext_is_rejected_by_default(self, session: Session) -> None:
        """静默返回明文的话，加密链路整个坏掉都不会有人发现。"""
        insert_raw(session, "sys_user", id=1, username="ohh", phone="13800138000")

        with pytest.raises(PlaintextInEncryptedColumn):
            session.execute(select(User).where(User.id == 1)).scalar_one()

    def test_plaintext_passes_when_the_column_opts_in(self, session: Session) -> None:
        """迁移期打开，把明文读出来重存一遍，迁完就关掉。"""
        insert_raw(session, "legacy_user", id=1, phone="13800138000")

        assert session.get(LegacyUser, 1).phone == "13800138000"
