"""日志渲染链。

直接构造 ProcessorFormatter 来验，不调 setup_logging：那个函数改的是进程级配置，
在测试里调一次会把后面所有用例的日志输出一起换掉。

这里盯两件事：第三方库那条路（不经过 structlog 的记录）有没有补齐共享字段，
以及 JSON 那一路有没有把堆栈留住。
"""

from __future__ import annotations

import json
import logging
import sys

import pytest
import structlog

from app.config import Settings
from app.core.logger import _log_config, _render_chain, _shared_processors
from app.core.requestid import NO_REQUEST_ID


def make_formatter(*, use_json: bool, verbose: bool = False) -> structlog.stdlib.ProcessorFormatter:
    return structlog.stdlib.ProcessorFormatter(
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            *_render_chain(use_json),
        ],
        foreign_pre_chain=_shared_processors(verbose=verbose),
    )


def levels_at(log_level: str, *, database_echo: bool = False) -> dict[str, str]:
    """按某组配置算出来的各 logger 档位。"""
    settings = Settings(log_level=log_level, database_echo=database_echo)
    loggers = _log_config(settings)["loggers"]
    return {name: conf.get("level") for name, conf in loggers.items()}


# 一眼认得出来的局部变量值，用来判断渲染器有没有把帧里的东西一起印出来
BULKY_LOCAL = "这个值不该出现在日志里"


def _raise_carrying_a_local(doomed: str = BULKY_LOCAL) -> None:
    """抛一个堆栈帧上挂着局部变量的异常。参数也算局部变量，show_locals 会把它印出来。"""
    raise RuntimeError("炸了")


def make_record(*, exc_info: object = None) -> logging.LogRecord:
    """一条没经过 structlog 的记录，uvicorn 和 SQLAlchemy 打的就长这样。"""
    return logging.LogRecord(
        "uvicorn.error",
        logging.ERROR,
        __file__,
        1,
        "启动失败：%s",
        ("端口被占用",),
        exc_info,  # type: ignore[arg-type]
        # 真实记录都带函数名，桩不给的话调用点那条用例会拿到 None
        func="startup",
    )


def test_a_third_party_record_is_rendered_as_json() -> None:
    rendered = json.loads(make_formatter(use_json=True).format(make_record()))

    assert rendered["event"] == "启动失败：端口被占用"
    assert rendered["logger"] == "uvicorn.error"
    assert rendered["level"] == "error"
    assert rendered["timestamp"]


def test_a_third_party_record_also_gets_a_request_id() -> None:
    """少了它，按 request_id 过滤时会把第三方库那几行整批漏掉。"""
    rendered = json.loads(make_formatter(use_json=True).format(make_record()))

    assert rendered["request_id"] == NO_REQUEST_ID


def test_json_keeps_the_traceback() -> None:
    """回归：不加 format_exc_info 的话这里会是 `<traceback object at 0x...>`，堆栈就丢了。"""
    try:
        raise RuntimeError("炸了")
    except RuntimeError:
        record = make_record(exc_info=True)
        record.exc_info = __import__("sys").exc_info()
        rendered = json.loads(make_formatter(use_json=True).format(record))

    assert "Traceback (most recent call last)" in rendered["exception"]
    assert "RuntimeError: 炸了" in rendered["exception"]


def test_the_console_traceback_leaves_the_frame_locals_out() -> None:
    """回归：装了 rich 时 structlog 默认挑 show_locals=True 的渲染器。

    一条 500 的堆栈上躺着 FastAPI 的 app、整张路由表、SQLAlchemy 的 metadata，逐个
    pretty-print 要转好几分钟、吃掉几个 G，整个进程就停在那条日志上。
    """
    try:
        _raise_carrying_a_local()
    except RuntimeError:
        record = make_record(exc_info=sys.exc_info())

    rendered = make_formatter(use_json=False).format(record)

    assert "RuntimeError: 炸了" in rendered
    assert BULKY_LOCAL not in rendered


def test_uvicorns_duplicate_colored_message_is_dropped() -> None:
    """uvicorn 每条日志都在 extra 里带一份带 ANSI 码的同内容消息，进 JSON 只是噪音。"""
    record = make_record()
    record.color_message = "Started server process [\x1b[36m%d\x1b[0m]"  # type: ignore[attr-defined]

    rendered = json.loads(make_formatter(use_json=True).format(record))

    assert "color_message" not in rendered


def test_json_survives_a_value_that_is_not_json_native() -> None:
    """default=str 的意义：少了它，带一个 Decimal 的日志会在序列化时炸掉，那行就没了。"""
    from decimal import Decimal

    record = make_record()
    record.amount = Decimal("1.50")  # type: ignore[attr-defined]

    rendered = json.loads(make_formatter(use_json=True).format(record))

    assert rendered["amount"] == "1.50"


@pytest.mark.parametrize("use_json", [True, False])
def test_both_shapes_render_without_blowing_up(use_json: bool) -> None:
    assert make_formatter(use_json=use_json).format(make_record())


# ---- 字段值是 bytes ----


def test_a_bytes_value_is_decoded_instead_of_escaped() -> None:
    """不解码的话 JSON 里是 "b'\\xe4\\xb8\\xad\\xe6\\x96\\x87'"，中文全成了转义序列。"""
    record = make_record()
    record.blob = "中文".encode()  # type: ignore[attr-defined]

    rendered = json.loads(make_formatter(use_json=True).format(record))

    assert rendered["blob"] == "中文"


# ---- 调用点信息只在排查时带 ----


def test_the_callsite_is_recorded_while_debugging() -> None:
    rendered = json.loads(make_formatter(use_json=True, verbose=True).format(make_record()))

    assert rendered["filename"]
    assert rendered["func_name"]
    assert rendered["lineno"]


def test_the_callsite_costs_nothing_at_the_default_level() -> None:
    """它每条日志都要走一遍调用栈，只在 LOG_LEVEL=DEBUG 才值这个钱。"""
    rendered = json.loads(make_formatter(use_json=True).format(make_record()))

    assert "filename" not in rendered
    assert "lineno" not in rendered


# ---- 第三方库的档位 ----


def test_third_party_libraries_stay_quiet_by_default() -> None:
    """没有自己级别的 logger 都落到根这一档。"""
    assert levels_at("INFO")[""] == "WARNING"


def test_third_party_libraries_speak_up_while_debugging() -> None:
    """redis 重连、httpx 请求这类线索，排查时要看得见。"""
    assert levels_at("DEBUG")[""] == "INFO"


def test_our_own_level_is_independent_of_the_third_party_one() -> None:
    assert levels_at("WARNING")["app"] == "WARNING"
    assert levels_at("DEBUG")["app"] == "DEBUG"


def test_sql_echo_is_never_turned_on_by_the_log_level() -> None:
    """回归：放开第三方档位后，sqlalchemy.engine 会跟着根走到 INFO，而它正是按 INFO 打
    语句的。钉死之后 SQL 只认 DATABASE_ECHO 一个开关。"""
    assert levels_at("DEBUG")["sqlalchemy.engine"] == "WARNING"


def test_sql_echo_is_turned_on_by_its_own_switch() -> None:
    """DATABASE_ECHO 走日志级别而不是引擎的 echo 参数，SQL 因此和别的日志同一个格式，
    还带得上 request_id。"""
    assert levels_at("INFO", database_echo=True)["sqlalchemy.engine"] == "INFO"


def test_uvicorns_own_access_log_is_silenced() -> None:
    """访问日志由 AccessLogMiddleware 记，它多出耗时、请求 id 和脱敏后的 query。

    两边都开的话每个请求出三行，而且 uvicorn 那行的字段还解析不出来。这里放开会让
    ACCESS_LOG_ENABLED=false 之后访问日志"自己长回来"，那才是真正难查的。
    """
    assert levels_at("DEBUG")["uvicorn.access"] == "WARNING"


def test_uvicorns_error_log_still_speaks() -> None:
    """静音的只有访问行。uvicorn.error 打的是启动失败、协议错误这些必须看见的东西。"""
    assert levels_at("INFO")["uvicorn.error"] == "INFO"
