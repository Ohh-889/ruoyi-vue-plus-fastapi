from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.config import Settings, get_settings
from app.infra.db import close_engine, get_engine, reset_session_factory, set_engine


@pytest.fixture(autouse=True)
async def _reset_singleton():
    """别让单例在用例之间串味。"""
    set_engine(None)
    reset_session_factory()
    yield
    await close_engine()
    reset_session_factory()


def test_singleton_is_reused() -> None:
    assert get_engine() is get_engine()


def test_engine_reads_settings() -> None:
    engine = get_engine()

    assert engine.url.render_as_string(hide_password=False) == get_settings().database_url


def test_unmocked_sessions_stay_in_the_pytest_directory(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """默认会话覆盖未显式替换的查询和后台审计，不能落到开发者的数据库。"""
    url = get_engine().url

    assert url.drivername == "sqlite+aiosqlite"
    assert url.database is not None
    assert Path(url.database).is_relative_to(tmp_path_factory.getbasetemp())


def test_engine_uses_the_async_mysql_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    """单独验证发行配置的驱动，只构造引擎，不连接 MySQL。"""
    monkeypatch.setattr(
        get_settings(), "database_url", Settings.model_fields["database_url"].default
    )
    assert get_engine().dialect.driver == "asyncmy"


def test_pool_pre_ping_is_on() -> None:
    """MySQL 会掐掉空闲连接，不探活就会有请求随机撞上死连接。"""
    assert get_engine().pool._pre_ping is True


async def test_close_releases_and_allows_rebuild() -> None:
    first = get_engine()
    await close_engine()

    assert get_engine() is not first


async def test_set_engine_swaps_in_sqlite() -> None:
    """非 HTTP 场景（迁移脚本、CLI、测试）靠这个换掉引擎。"""
    fake: AsyncEngine = create_async_engine("sqlite+aiosqlite://")
    set_engine(fake)

    assert get_engine() is fake
