"""数据库引擎：持有连接池，全局单例。

`create_async_engine` 只是配置连接池，不会立刻连接，真正建连接是第一次执行语句时。所以
lifespan 里调 `get_engine()` 只能暴露连接串本身的语法错误，连不上要等第一条 SQL。
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.config import get_settings

_engine: AsyncEngine | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(
            settings.database_url,
            echo=settings.database_echo,
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            pool_timeout=settings.database_pool_timeout,
            pool_recycle=settings.database_pool_recycle,
            # 取出连接前先探活。MySQL 会单方面掐掉空闲连接，不探活的话池子里的死连接会以
            # "Lost connection" 的形式随机打到某个请求上。
            pool_pre_ping=True,
        )
    return _engine


def set_engine(engine: AsyncEngine | None) -> None:
    """测试用：替换单例。传 None 表示重置。"""
    global _engine
    _engine = engine


async def close_engine() -> None:
    global _engine
    if _engine is not None:
        await _engine.dispose()
        _engine = None
