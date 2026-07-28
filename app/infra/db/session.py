"""会话工厂与请求级会话。

**这里不 commit。** 事务边界属于用例（`application/commands.py`），由它自己调
`await session.commit()`。放在依赖里按"请求成功就提交"会让一个用例里的多次写各成一个事务，
中间失败就留下写了一半的数据，而且接口层从此隐含了一条业务决定。

代价是用例忘了 commit 时数据会被静默丢掉（退出时回滚，不报错）。写用例的测试必须断言数据
真的落库了，只断言返回值发现不了这种情况。
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.infra.db.engine import get_engine

_factory: async_sessionmaker[AsyncSession] | None = None
# 工厂缓存的是"绑在哪个 engine 上"，测试里 set_engine() 换掉引擎后要重新建工厂，
# 否则会话还连着上一个已经 dispose 掉的池子。
_factory_engine: AsyncEngine | None = None


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _factory, _factory_engine
    engine = get_engine()
    if _factory is None or _factory_engine is not engine:
        _factory = async_sessionmaker(
            engine,
            # 提交后不过期实例属性。默认的 True 会让 commit 之后读任何字段都触发一次
            # 重新查询，而异步下的隐式 IO 直接抛 MissingGreenlet —— 返回刚写入的对象
            # 就会炸，且只在真跑起来时才暴露。
            expire_on_commit=False,
        )
        _factory_engine = engine
    return _factory


def reset_session_factory() -> None:
    """测试用：丢掉缓存的工厂。"""
    global _factory, _factory_engine
    _factory = None
    _factory_engine = None


async def session_scope() -> AsyncIterator[AsyncSession]:
    """一个请求一个会话，退出时关闭（未提交的改动随之回滚）。"""
    async with get_session_factory()() as session:
        yield session
