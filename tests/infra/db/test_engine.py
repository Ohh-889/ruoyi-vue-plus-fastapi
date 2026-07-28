import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.config import get_settings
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


def test_engine_uses_the_async_mysql_driver() -> None:
    """驱动写错在这里就该发现，不然要等第一条 SQL 才炸。"""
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
