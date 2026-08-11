"""SSE 响应体生成器：连接注册、心跳、会话复核。

对应 WebSocket 那边的 ``handle_websocket``，少了收消息那一半 —— SSE 是单向的，前端要给
服务端发东西只能另开一个普通 HTTP 请求。心跳因此也只能由服务端单向发注释行，前端没有
"回一个 pong"的机会。
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import AsyncIterator
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime

import structlog

from app.infra.realtime import (
    ConnectionRegistry,
    CredentialStale,
    ManagedConnection,
    RealtimePrincipal,
    SessionInvalid,
    SessionValidator,
    encode_ready,
)
from app.infra.realtime.constants import INTERNAL_ERROR, POLICY_VIOLATION, TOKEN_STALE
from app.infra.sse.sink import SseSink
from app.infra.sse.stream import (
    MESSAGE_EVENT,
    READY_EVENT,
    format_close,
    format_comment,
    format_event,
    format_retry,
)

logger = structlog.get_logger(__name__)

# 注册表里给这条连接打的标签，和 WebSocket 那边的 TRANSPORT 一样只进日志，不参与寻址。
TRANSPORT = "sse"


@dataclass(frozen=True, slots=True)
class SseHandlerOptions:
    """这条连接的运行参数，全部来自 settings，由 app.api.sse 装进来。

    比 WebSocket 那份多了心跳和重连间隔：WebSocket 的心跳由前端发 ping 驱动，SSE 是单向的，
    只能服务端自己按时发注释行。
    """

    # 单条消息交给响应体生成器的超时。超了算慢客户端。
    send_timeout: float
    # 每连接等待发送的条数上限。
    outbound_queue_size: int
    # 每连接等待发送的累计字节上限，内存的实际预算。
    outbound_buffer_size: int
    # 隔多久回头核一次登录状态。
    auth_check_interval: float
    # 空闲多久发一行注释。反代和网关都有空闲超时，一段时间没有任何字节就会把连接掐掉，
    # 而 EventSource 只会静默重连，前端表现成"隔几分钟闪断一次"。
    ping_interval: float
    # 告诉 EventSource 断线后隔多久重连。不发浏览器用自己的默认值（通常 3 秒）。
    retry_ms: int


async def sse_events(
    *,
    # 握手时确定的身份，定期复核会把它换成新的。
    principal: RealtimePrincipal,
    # 复核回调，和 WebSocket 共用同一套契约。
    validate_session: SessionValidator,
    registry: ConnectionRegistry,
    options: SseHandlerOptions,
) -> AsyncIterator[str]:
    """注册连接并持续产出事件流，直到客户端断开或会话失效。

    这是个生成器，由 StreamingResponse 迭代驱动：它 yield 什么前端才收到什么。没有收消息
    那一半，SSE 协议上就是单向的。
    """
    sink = SseSink()
    connection = await registry.connect(
        sink,
        principal.user_id,
        tenant_id=principal.tenant_id,
        transport=TRANSPORT,
        send_timeout=options.send_timeout,
        buffer_size_limit=options.outbound_buffer_size,
        queue_size_limit=options.outbound_queue_size,
    )
    # 这条连接的每一行日志都要认得出是谁的，绑一次，后面统一用 log
    log = logger.bind(connection_id=connection.id, user_id=principal.user_id)
    try:
        # connect() 之后的所有代码都必须在 try 里：漏在外面的话，那几行一旦抛异常，
        # finally 不执行，连接和它的写协程会一直挂到进程退出。
        log.info(
            "SSE 已连接",
            tenant_id=principal.tenant_id,
            user_connection_count=await registry.connection_count(principal.user_id),
        )
        yield format_retry(options.retry_ms)
        # 和 WebSocket 保持同一个契约：前端收到 ready 才算连上。SSE 这边 onopen 本来就够用
        # （认证失败是 401，流根本不会开），发它是为了让前端两种传输共用一套连接状态机。
        # 它顺带把响应头顶出去 —— 不发任何东西的话反代可能一直不 flush，前端要等到第一条
        # 业务消息才触发 onopen，看起来就像连不上。
        yield format_event(
            READY_EVENT,
            encode_ready(
                connection_id=connection.id,
                user_id=principal.user_id,
                transport=TRANSPORT,
            ),
        )

        loop = asyncio.get_running_loop()
        next_auth_check = loop.time() + options.auth_check_interval
        while True:
            # 不设期限的令牌取 inf，理由同 websocket/handler.py 那一处
            expires_in = (
                (principal.expires_at - datetime.now(UTC)).total_seconds()
                if principal.expires_at is not None
                else math.inf
            )
            if expires_in <= 0:
                yield await _terminate(registry, connection, TOKEN_STALE, "登录已过期")
                return
            if loop.time() >= next_auth_check:
                try:
                    principal = await validate_session()
                except CredentialStale:
                    yield await _terminate(registry, connection, TOKEN_STALE, "令牌已轮换")
                    return
                except SessionInvalid:
                    yield await _terminate(registry, connection, POLICY_VIOLATION, "登录状态已失效")
                    return
                except Exception:
                    log.exception("SSE 会话复核服务异常")
                    yield await _terminate(registry, connection, INTERNAL_ERROR, "SSE 服务异常")
                    return
                next_auth_check = loop.time() + options.auth_check_interval
                continue

            # 三个期限取最近的：该发心跳了、该复核了、令牌该过期了。少算任何一个，那件事
            # 就会被一条安静的连接无限推迟。
            timeout = min(expires_in, next_auth_check - loop.time(), options.ping_interval)
            try:
                chunk = await asyncio.wait_for(sink.next_chunk(), timeout=timeout)
            except TimeoutError:
                # 空闲到点，发一行注释顶开代理的空闲超时。客户端不会把它当成事件。
                yield format_comment("ping")
                continue

            if chunk.text is None:
                # 别处调了 connection.close()，比如被踢下线或者应用正在关闭
                code, reason = sink.close_info
                yield format_close(code, reason)
                return
            yield format_event(MESSAGE_EVENT, chunk.text)
            # yield 之后才执行到这里，说明上一条已经真的写出去了，可以放行下一条
            chunk.done()
    finally:
        await _detach(registry, connection)
        log.info(
            "SSE 已断开",
            user_connection_count=await registry.connection_count(principal.user_id),
            local_connection_count=await registry.connection_count(),
        )


async def _terminate(
    registry: ConnectionRegistry,
    connection: ManagedConnection,
    # 要送到前端的关闭码，前端按它决定停还是重连。
    code: int,
    reason: str,
) -> str:
    """摘掉连接、停掉写协程，并给出要发给前端的结束事件。

    这一步不能只发事件就走：``yield`` 之后 ``return`` 要等下一次拉取才执行，中间这段时间
    连接还挂在注册表上，期间的每次群发都会挑中它、发失败、再清理一遍。写协程同样得停掉，
    否则它可能正卡在一条再也没人来取的消息上。
    """
    logger.info(
        "SSE 服务端主动结束",
        connection_id=connection.id,
        user_id=connection.user_id,
        code=code,
        reason=reason,
    )
    await registry.disconnect(connection, code=code, reason=reason)
    return format_close(code, reason)


async def _detach(registry: ConnectionRegistry, connection: ManagedConnection) -> None:
    """把连接从注册表里摘掉。

    客户端断开时这个清理跑在已经被取消的任务里，直接 await 会在第一个 await 点立刻再抛
    CancelledError，连接就永远留在注册表里，后续每次群发都会挑中它、发失败、再清理一遍。
    所以交给一个独立任务做，取消传不进去。
    """
    cleanup = asyncio.create_task(registry.disconnect(connection))
    with suppress(asyncio.CancelledError):
        await asyncio.shield(cleanup)
