"""日志基建：structlog 产出结构化字段，标准 logging 负责最终输出。

业务里这样写，字段是字段，不拼进句子：

    import structlog

    logger = structlog.get_logger(__name__)
    logger.info("令牌已签发", user_id=user.id, client_id=client.id)

拼进句子的值到了日志系统里就只是一串文本，想按 user_id 捞出某个人的全部操作，只能写正则去
猜。分开之后 JSON 那一路直接就是可查询的字段。

两条链接到同一个渲染器上。structlog 那条负责我们自己的日志，标准 logging 那条负责 uvicorn、
SQLAlchemy 这些只认标准库的第三方库。共享处理器（时间戳、级别、请求 id）两条都过，所以输出
里没有两种形状。

输出形态由 `LOG_JSON` 切：关着是给人看的彩色单行，开着是给采集器看的 JSON。
"""

from __future__ import annotations

import logging.config
from typing import Any

import structlog
from structlog.typing import EventDict, Processor

from app.config import Settings
from app.core.requestid import add_request_id


def _drop_color_message(_logger: object, _method_name: str, event_dict: EventDict) -> EventDict:
    """uvicorn 往 extra 里塞了一份带 ANSI 颜色码的同内容消息，ExtraAdder 会把它捡进来。

    留着的话每条 uvicorn 日志都会多一个塞满转义符的重复字段。
    """
    event_dict.pop("color_message", None)
    return event_dict


def _is_verbose(settings: Settings) -> bool:
    """LOG_LEVEL=DEBUG 就是"我正在排查"，调用点信息和第三方库档位都按它放宽。"""
    return settings.log_level == "DEBUG"


def _shared_processors(*, verbose: bool = False) -> list[Processor]:
    """structlog 和标准 logging 两条链都要经过的处理器。"""
    processors: list[Processor] = [
        add_request_id,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=False),
        # 让第三方库 `logger.info("...", extra={"order_id": 1})` 里的字段也变成结构化字段
        structlog.stdlib.ExtraAdder(),
        _drop_color_message,
        # 字段值是 bytes 时先解成 str。不解的话 JSON 那一路会输出 "b'\\xe4\\xb8\\xad'"，
        # 中文全成了转义序列。
        structlog.processors.UnicodeDecoder(),
    ]
    if verbose:
        # 排查时把文件、函数、行号带上，看到一行日志就能直接跳到现场。
        # 只在 LOG_LEVEL=DEBUG 加：它每条日志都要走一遍调用栈，平时不值这个钱。
        processors.append(
            structlog.processors.CallsiteParameterAdder(
                {
                    structlog.processors.CallsiteParameter.FILENAME,
                    structlog.processors.CallsiteParameter.FUNC_NAME,
                    structlog.processors.CallsiteParameter.LINENO,
                }
            )
        )
    return processors


def _render_chain(use_json: bool) -> list[Processor]:
    """渲染这一段。两种形态对异常的处理不同，所以连渲染器一起给。"""
    if use_json:
        return [
            # 少了这一步，exc_info 会被 JSON 序列化成 traceback 对象的 repr
            # （`<traceback object at 0x...>`），堆栈就此丢掉。
            structlog.processors.format_exc_info,
            # default=str 兜底 datetime / Decimal / UUID 这些不是原生 JSON 类型的值，
            # 少了它，某条日志带上一个这样的值就会在序列化时炸掉，那条日志直接没了。
            # ensure_ascii=False 让中文原样输出，不然满屏 \uXXXX。
            structlog.processors.JSONRenderer(default=str, ensure_ascii=False),
        ]
    # ConsoleRenderer 自己会把 exc_info 渲染成堆栈，不要在它前面加 format_exc_info。
    #
    # 堆栈格式化器钉死成 plain_traceback，别让 structlog 自己挑。装了 rich 它会挑
    # RichTracebackFormatter，那个默认 show_locals=True，而一条 500 的堆栈上躺着 FastAPI 的
    # app、整张路由表、SQLAlchemy 的 metadata。实测一条异常就能让进程转好几分钟、吃掉几个 G。
    # rich 又只是 import-linter 的传递依赖（dev 组），生产 `uv sync --no-dev` 之后没有它。
    # 不钉的话同一条异常在开发机上卡死，在线上一切正常。
    return [
        structlog.dev.ConsoleRenderer(
            colors=True, exception_formatter=structlog.dev.plain_traceback
        )
    ]


def _log_config(settings: Settings) -> dict[str, Any]:
    """给 `dictConfig` 的那份配置。单独拿出来是为了能直接断言各 logger 的档位。"""
    verbose = _is_verbose(settings)
    shared = _shared_processors(verbose=verbose)
    # 排查时让第三方库也说话（redis 重连、httpx 请求这类线索），平时压到 WARNING，
    # 不然它们会把业务日志淹掉。不给到 DEBUG：asyncio 和连接池那一档全是噪音。
    third_party_level = "INFO" if verbose else "WARNING"

    return {
        "version": 1,
        # 不能禁用已存在的 logger，否则先于我们配好的 uvicorn 那几个会被静音
        "disable_existing_loggers": False,
        "formatters": {
            "structured": {
                "()": structlog.stdlib.ProcessorFormatter,
                "processors": [
                    structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                    *_render_chain(settings.log_json),
                ],
                # 只对没经过 structlog 的记录生效，补上共享字段，让第三方库的日志
                # 和我们自己的长一样
                "foreign_pre_chain": shared,
            },
        },
        "handlers": {
            "default": {
                "class": "logging.StreamHandler",
                "formatter": "structured",
            },
        },
        "loggers": {
            # 没有自己级别的 logger 都落到根这一档，第三方库因此不刷屏。它挡不住 app 的
            # DEBUG：过滤发生在产生记录的那个 logger 上，之后只看 handler 的级别。
            "": {"handlers": ["default"], "level": third_party_level},
            "app": {"level": settings.log_level},
            # uvicorn 自带 handler 且不向上传播，不接管的话它那几行是另一种格式，
            # JSON 采集时会成为解析不了的杂质
            "uvicorn": {"handlers": ["default"], "level": "INFO", "propagate": False},
            "uvicorn.error": {"handlers": ["default"], "level": "INFO", "propagate": False},
            # uvicorn 的访问行钉在 WARNING，也就是不打。同一件事由 AccessLogMiddleware 记，
            # 它多出耗时、请求 id 和脱敏后的 query；两边都开的话每个请求出三行。
            # 访问日志的开关只有 ACCESS_LOG_ENABLED。
            "uvicorn.access": {"handlers": ["default"], "level": "WARNING", "propagate": False},
            # SQL 回显只认 DATABASE_ECHO。这一行同时干两件事：开着时把语句放出来，关着时
            # 钉在 WARNING —— 不钉的话它会跟着第三方那一档走到 INFO，而 SQLAlchemy 正是按
            # INFO 打语句的，LOG_LEVEL=DEBUG 就意外变成了全量 SQL 回显。
            # 引擎那边不传 echo，理由见 infra/db/engine.py。
            "sqlalchemy.engine": {"level": "INFO" if settings.database_echo else "WARNING"},
        },
    }


def setup_logging(settings: Settings) -> None:
    """配置全局日志，在 app 和 worker 两个入口各调一次。

    调用点必须早于任何一行日志：配置之前打的日志走的是标准库的默认配置，格式对不上，
    级别也不对。
    """
    logging.config.dictConfig(_log_config(settings))

    structlog.configure(
        processors=[
            # 先按级别短路，不够级别的省掉后面所有处理
            structlog.stdlib.filter_by_level,
            *_shared_processors(verbose=_is_verbose(settings)),
            # 迁移期的保险：漏改成 logger.info("%s", x) 的地方照样渲染得出来
            structlog.stdlib.PositionalArgumentsFormatter(),
            structlog.processors.StackInfoRenderer(),
            # 交给上面那个 ProcessorFormatter 做最终渲染，exc_info 由它自己处理
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )
