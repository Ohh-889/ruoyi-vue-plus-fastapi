"""从真实的历史迁移开始，检查旧库升级和预置管理员的一次性初始化。"""

from __future__ import annotations

import hashlib
import io
from collections.abc import AsyncIterator

import pytest
from alembic.config import Config as AlembicConfig
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, select, update
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.security import verify_password
from app.core.tenant import DEFAULT_TENANT_ID
from app.modules.config.constants import INIT_PASSWORD_KEY, ConfigType
from app.modules.config.models import Config
from app.modules.dept.repository import DeptRepository
from app.modules.dept.service import DeptService
from app.modules.user.directory import UserDirectory
from app.modules.user.exceptions import UserDisabled
from app.modules.user.models import User
from app.modules.user.repository import UserRepository
from app.modules.user.service import UserService
from app.shared.enums import Status
from scripts.init_admin import _read_password, initialize_admin

_FIX = "b5aa2d3d0324"


def _migrate(connection: Connection, *revisions: str) -> None:
    scripts = ScriptDirectory.from_config(AlembicConfig("alembic.ini"))
    with Operations.context(MigrationContext.configure(connection)):
        for identifier in revisions:
            revision = scripts.get_revision(identifier)
            assert revision is not None
            revision.module.upgrade()


def _sha2(value: str | None, bits: int) -> str | None:
    """SQLite 没有 MySQL 的 SHA2，NULL 输入返回 NULL。"""
    assert bits == 256
    return hashlib.sha256(value.encode()).hexdigest() if value is not None else None


@pytest.fixture
async def seeded() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://")
    try:
        async with engine.begin() as connection:
            raw = await connection.get_raw_connection()
            assert raw.driver_connection is not None
            await raw.driver_connection.create_function("sha2", 2, _sha2)
            await connection.run_sync(
                _migrate,
                "449547551283",
                "fe995a5c583b",
                "ac5b8fdd56b6",
                "311c23b3f79c",
                "a1c7d5e93b40",
                "f3b18c2a7d64",
            )
        async with AsyncSession(engine) as session:
            yield session
    finally:
        await engine.dispose()


async def _upgrade(session: AsyncSession) -> None:
    await (await session.connection()).run_sync(_migrate, _FIX)
    await session.commit()


async def test_only_the_seed_admin_can_be_activated_and_only_once(seeded: AsyncSession) -> None:
    await _upgrade(seeded)
    users = list((await seeded.scalars(select(User).order_by(User.id))).all())
    import_password = await seeded.scalar(
        select(Config.config_value).where(Config.config_key == INIT_PASSWORD_KEY)
    )

    assert [user.id for user in users] == [1, 3, 4]
    assert all(user.status == Status.DISABLED for user in users)
    assert users[0].email is None and users[0].phonenumber is None
    assert all(user.password == "" for user in users[1:])
    assert not verify_password("", users[0].password)
    assert import_password == ""

    await initialize_admin(seeded, "first-admin-pass")
    with pytest.raises(SystemExit, match="不能重置"):
        await initialize_admin(seeded, "second-admin-pass")

    active = (await seeded.scalars(select(User).where(User.status == Status.NORMAL))).one()
    assert active.id == 1
    assert verify_password("first-admin-pass", active.password)


async def test_an_already_disabled_admin_stays_disabled(seeded: AsyncSession) -> None:
    await seeded.execute(update(User).where(User.id == 1).values(status=Status.DISABLED))
    await _upgrade(seeded)

    with pytest.raises(SystemExit, match="不能重置"):
        await initialize_admin(seeded, "first-admin-pass")
    admin = await seeded.get(User, 1)
    assert admin is not None and admin.status == Status.DISABLED and admin.password == ""


async def test_upgrading_preserves_custom_credentials_and_import_settings(
    seeded: AsyncSession,
) -> None:
    inherited = await seeded.scalar(
        select(Config.config_value).where(Config.config_key == INIT_PASSWORD_KEY)
    )
    await seeded.execute(update(User).where(User.id.in_((1, 3))).values(password="custom-hash"))
    await seeded.execute(
        update(Config).where(Config.config_key == INIT_PASSWORD_KEY).values(config_value="custom")
    )
    seeded.add(
        Config(
            config_name="独立设置",
            config_key=INIT_PASSWORD_KEY,
            config_type=ConfigType.BUILTIN,
            tenant_id="000001",
            config_value=inherited,
        )
    )
    await seeded.flush()
    await _upgrade(seeded)

    with pytest.raises(SystemExit, match="不能重置"):
        await initialize_admin(seeded, "first-admin-pass")
    active = await seeded.scalars(select(User.id).where(User.status == Status.NORMAL))
    assert set(active) == {1, 3}
    assert await seeded.scalar(select(User.password).where(User.id == 1)) == "custom-hash"
    passwords = await seeded.execute(
        select(Config.tenant_id, Config.config_value).where(Config.config_key == INIT_PASSWORD_KEY)
    )
    assert set(passwords) == {(DEFAULT_TENANT_ID, "custom"), ("000001", "")}


async def test_uninitialized_admin_cannot_log_in_with_a_code(seeded: AsyncSession) -> None:
    email, phone = "owner@example.com", "13800000001"
    await seeded.execute(update(User).where(User.id == 1).values(email=email, phonenumber=phone))
    await _upgrade(seeded)
    repo = UserRepository(seeded)
    service = UserService(seeded, repo, DeptService(DeptRepository(seeded), UserDirectory(repo)))

    with pytest.raises(UserDisabled):
        await service.get_active_by_email(DEFAULT_TENANT_ID, email)
    with pytest.raises(UserDisabled):
        await service.get_active_by_phone(DEFAULT_TENANT_ID, phone)


@pytest.mark.parametrize("password", ["", "too-short", " " * 15, "a" * 21, "🐈" * 19])
async def test_invalid_password_cannot_activate_the_admin(
    seeded: AsyncSession, password: str
) -> None:
    await _upgrade(seeded)

    with pytest.raises(SystemExit, match="密码"):
        await initialize_admin(seeded, password)
    assert await seeded.scalar(select(User.status).where(User.id == 1)) == Status.DISABLED


def test_reading_a_secret_from_stdin_does_not_echo_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("first-admin-pass\r\n"))

    assert _read_password(password_stdin=True) == "first-admin-pass"
    assert capsys.readouterr() == ("", "")
