from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, String, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from app.core.fieldcrypt import Keyring, set_keyring
from app.infra.db.types import BlindIndex, EncryptedStr, register_blind_index_sync


class Base(DeclarativeBase):
    pass


class User(Base):
    """跑在 sqlite 上的临时模型，只为验证列类型的读写行为。"""

    __tablename__ = "sys_user"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64))
    phone: Mapped[str | None] = mapped_column(EncryptedStr(256), nullable=True)
    phone_index: Mapped[str | None] = mapped_column(BlindIndex("phone"), index=True, nullable=True)


class LegacyUser(Base):
    """迁移期的那张表：加密之前写进去的明文还在里面躺着。"""

    __tablename__ = "legacy_user"

    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str | None] = mapped_column(
        EncryptedStr(256, allow_plaintext_reads=True), nullable=True
    )


@pytest.fixture
def engine(keyring: Keyring) -> Iterator[Engine]:
    """内存 sqlite。列类型的行为要真的走一遍 SQL 才算验证过。"""
    set_keyring(keyring)
    register_blind_index_sync()
    created = create_engine("sqlite://")
    Base.metadata.create_all(created)
    yield created
    created.dispose()
    set_keyring(None)


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with Session(engine) as opened:
        yield opened


@pytest.fixture
def executed_sql(engine: Engine) -> Iterator[list[str]]:
    """收集真正发出去的 SQL，用来断言某一列有没有进 UPDATE。"""
    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany) -> None:  # noqa: ANN001
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    yield statements
    event.remove(engine, "before_cursor_execute", record)


def raw_column(session: Session, table: str, column: str, row_id: int) -> str | None:
    """绕开列类型，看库里真正存着什么。"""
    statement = text(f"SELECT {column} FROM {table} WHERE id = :id")  # noqa: S608
    return session.execute(statement, {"id": row_id}).scalar_one()


def insert_raw(session: Session, table: str, **values: object) -> None:
    """不经过列类型直接写一行，模拟加密之前的存量数据。"""
    columns = ", ".join(values)
    placeholders = ", ".join(f":{name}" for name in values)
    session.execute(text(f"INSERT INTO {table} ({columns}) VALUES ({placeholders})"), values)  # noqa: S608
    session.commit()
