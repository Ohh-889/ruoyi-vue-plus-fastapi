"""事件 → sys_oper_log 的转换和落库，连内存 sqlite。

采集端用字符串枚举、表用整数码，两边对不上是那种"跑得通但报表全错"的问题，所以逐个盯死。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.operlog import BusinessType, OperatorType, OperLogEvent, OperStatus
from app.infra.db import Base
from app.infra.db.tenant import DEFAULT_TENANT_ID
from app.modules.operlog.constants import (
    BUSINESS_TYPE_CODES,
    OPERATOR_TYPE_CODES,
    STATUS_CODES,
)
from app.modules.operlog.models import OperLog
from app.modules.operlog.sink import DbSink, to_model


def an_event(**overrides: object) -> OperLogEvent:
    fields: dict[str, object] = {
        "title": "用户管理",
        "business_type": BusinessType.INSERT,
        "operator_type": OperatorType.MANAGE,
        "status": OperStatus.SUCCESS,
        "tenant_id": "000001",
        "handler": "app.modules.user.router.create_user",
        "request_method": "POST",
        "oper_url": "/api/v1/users",
        "oper_ip": "10.0.0.9",
        "oper_name": "alice",
        "dept_name": "研发部",
        "oper_param": '{"body": {"username": "bob"}}',
        "json_result": '{"code": "0000"}',
        "error_msg": None,
        "status_code": 200,
        "cost_ms": 12,
        "oper_time": datetime.now(UTC),
    }
    return OperLogEvent(**(fields | overrides))  # type: ignore[arg-type]


@pytest.fixture
async def session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield async_sessionmaker(engine, expire_on_commit=False)

    await engine.dispose()


async def rows(factory: async_sessionmaker[AsyncSession]) -> list[OperLog]:
    async with factory() as session:
        return list((await session.scalars(select(OperLog))).all())


# --- 转换 ---------------------------------------------------------------------


def test_the_business_type_becomes_the_number_the_table_stores() -> None:
    """采集端是 "insert"，表里是 1。存字符串的话存量报表的 SQL 全查不出来。"""
    assert to_model(an_event(business_type=BusinessType.DELETE)).business_type == 3


def test_every_business_type_has_a_number() -> None:
    """漏一个会静默落成 0（其它），报表上看不出错。"""
    assert set(BUSINESS_TYPE_CODES) == set(BusinessType)


def test_every_status_has_a_number() -> None:
    assert set(STATUS_CODES) == set(OperStatus)


def test_every_operator_type_has_a_number() -> None:
    assert set(OPERATOR_TYPE_CODES) == set(OperatorType)


def test_the_operator_type_becomes_the_number_the_table_stores() -> None:
    """默认 MANAGE（后台用户），落成 1。这一列的用途就是筛"后台干的"。"""
    assert to_model(an_event()).operator_type == 1
    assert to_model(an_event(operator_type=OperatorType.MOBILE)).operator_type == 2


def test_a_failure_is_stored_as_one() -> None:
    assert to_model(an_event(status=OperStatus.FAIL)).status == 1


def test_the_handler_lands_in_the_method_column() -> None:
    """RuoYi 那一列存的是"哪个方法处理的"，这里是端点的完整路径。"""
    assert to_model(an_event()).method == "app.modules.user.router.create_user"


def test_an_anonymous_call_falls_back_to_the_default_tenant() -> None:
    """登录、发码这些接口没有租户上下文。留空会撞非空约束，让整批日志写不进去。"""
    assert to_model(an_event(tenant_id=None)).tenant_id == DEFAULT_TENANT_ID


def test_nothing_becomes_none() -> None:
    """这些列都是非空的，None 会让整批插入失败。"""
    entry = to_model(an_event(oper_name=None, oper_ip=None, oper_param=None, json_result=None))

    assert (entry.oper_name, entry.oper_ip, entry.oper_param, entry.json_result) == ("", "", "", "")


def test_an_overlong_value_is_truncated_instead_of_exploding() -> None:
    """日志是旁路，一个超长的值不该把这批写入弄失败。"""
    entry = to_model(an_event(oper_param="x" * 9000, oper_url="/u/" + "y" * 500))

    assert len(entry.oper_param) == 4000
    assert len(entry.oper_url) == 255


# --- 落库 ---------------------------------------------------------------------


async def test_a_batch_lands_in_one_go(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await DbSink(session_factory).write([an_event(), an_event(oper_name="bob")])

    saved = await rows(session_factory)

    assert sorted(row.oper_name for row in saved) == ["alice", "bob"]


async def test_the_row_keeps_what_the_event_carried(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await DbSink(session_factory).write([an_event()])

    saved = (await rows(session_factory))[0]

    assert saved.tenant_id == "000001"
    assert saved.title == "用户管理"
    assert saved.oper_url == "/api/v1/users"
    assert saved.oper_ip == "10.0.0.9"
    assert saved.cost_time == 12
    assert saved.oper_time is not None


async def test_writing_nothing_is_not_an_error(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await DbSink(session_factory).write([])

    assert await rows(session_factory) == []
