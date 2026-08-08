"""连接建立后的 WebSocket 消息处理循环。"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.core.codes import Code
from app.infra.realtime import (
    ConnectionRegistry,
    ConnectionSendError,
    CredentialStale,
    InboundCommand,
    InboundDispatcher,
    InboundMessage,
    ManagedConnection,
    OutboundBufferFull,
    RealtimePrincipal,
    SessionInvalid,
    SessionValidator,
    UnsupportedMessageType,
    encode_message,
    encode_ready,
)
from app.infra.realtime.constants import MESSAGE_ERROR, RESULT_SUFFIX
from app.infra.websocket.constants import (
    INTERNAL_ERROR,
    MESSAGE_TOO_BIG,
    PING,
    POLICY_VIOLATION,
    PONG,
    TOKEN_STALE,
    TRY_AGAIN_LATER,
)
from app.infra.websocket.sink import WebSocketSink

logger = logging.getLogger(__name__)

# 注册表里给这条连接打的标签。只进日志和写协程的名字，不参与寻址 —— 投递按人找连接。
TRANSPORT = "websocket"


@dataclass(frozen=True, slots=True)
class WebSocketHandlerOptions:
    """这条连接的运行参数，全部来自 settings，由 app.api.websocket 装进来。

    做成一个对象而不是散着传：加一项配置时只改这里和装配处，函数签名不用跟着长。
    """

    # 上行文本的字节上限。超了直接关连接（1009），因为客户端已经在乱发了。
    max_message_size: int
    # 单条消息交给 socket 的超时。超了算慢客户端。
    send_timeout: float
    # 每连接等待发送的条数上限。
    outbound_queue_size: int
    # 每连接等待发送的累计字节上限。它才是内存的实际预算，见 README 的容量表。
    outbound_buffer_size: int
    # 隔多久回头问一次"这次登录还在吗"。长连接只在握手时核过一次凭据，之后几小时都不核，
    # 所以强制下线最多晚这么久生效。
    auth_check_interval: float


async def handle_websocket(
    websocket: WebSocket,
    *,
    # 握手时确定的身份。定期复核会把它换成新的，所以循环里每次都重新读它的字段。
    principal: RealtimePrincipal,
    # 复核回调。基础设施不认识 auth 模块，只认这个函数和它抛的两种异常。
    validate_session: SessionValidator,
    registry: ConnectionRegistry,
    # 上行消息按 type 找处理器的路由表。这一层不认识业务，处理器由各模块登记。
    dispatcher: InboundDispatcher,
    options: WebSocketHandlerOptions,
) -> None:
    """注册连接并处理消息，直到客户端断开或会话失效。

    调用方不需要自己 accept：`registry.connect` 会通过 sink 完成握手。返回即表示这条连接
    已经从注册表里摘掉了。
    """
    connection = await registry.connect(
        WebSocketSink(websocket),
        principal.user_id,
        tenant_id=principal.tenant_id,
        transport=TRANSPORT,
        send_timeout=options.send_timeout,
        buffer_size_limit=options.outbound_buffer_size,
        queue_size_limit=options.outbound_queue_size,
    )
    try:
        # connect() 之后的所有代码都必须在 try 里：漏在外面的话，那几行一旦抛异常，
        # finally 不执行，连接和它的写协程会一直挂到进程退出。
        # 带上这个人当前的连接数：多设备、多标签页、WebSocket 和 SSE 并存都会让它大于 1，
        # 排查"消息收到两条"时先看这个。
        logger.info(
            "WebSocket 已连接 connection_id=%s user_id=%s tenant_id=%s 该用户连接数=%d",
            connection.id,
            principal.user_id,
            principal.tenant_id,
            await registry.connection_count(principal.user_id),
        )
        # 前端要等这条才算连上。onopen 不行：握手失败也得先 accept 才发得出关闭码，
        # 那种情况下 onopen 照样触发，之后才 onclose。
        await connection.send_text(
            encode_ready(
                connection_id=connection.id,
                user_id=principal.user_id,
                transport=TRANSPORT,
            )
        )
        loop = asyncio.get_running_loop()
        # 下一次复核的时刻。用 loop.time() 这个单调时钟而不是墙上时间：改系统时间或者夏令时
        # 切换会让墙上时间往回跳，那时复核要么提前刷屏、要么几个小时都不做。
        next_auth_check = loop.time() + options.auth_check_interval
        while True:
            # 令牌到点就精确掐断，不等下一次复核。复核间隔默认 60 秒，靠它兜的话一张已经
            # 过期的令牌最多还能多用一分钟。
            expires_in = (principal.expires_at - datetime.now(UTC)).total_seconds()
            if expires_in <= 0:
                logger.info(
                    "WebSocket 令牌已到期，主动关闭 connection_id=%s user_id=%s",
                    connection.id,
                    principal.user_id,
                )
                await connection.close(code=TOKEN_STALE, reason="登录已过期")
                return
            if loop.time() >= next_auth_check:
                # 这三种关闭前端的应对完全不同（换令牌重连 / 跳登录页 / 退避重连），日志里
                # 分开写，"用户一直被踢"的时候才知道是哪一种。
                try:
                    principal = await validate_session()
                except CredentialStale:
                    logger.info(
                        "WebSocket 令牌已轮换，主动关闭 connection_id=%s user_id=%s",
                        connection.id,
                        principal.user_id,
                    )
                    await connection.close(code=TOKEN_STALE, reason="令牌已轮换")
                    return
                except SessionInvalid:
                    logger.info(
                        "WebSocket 登录状态已失效，主动关闭 connection_id=%s user_id=%s",
                        connection.id,
                        principal.user_id,
                    )
                    await connection.close(code=POLICY_VIOLATION, reason="登录状态已失效")
                    return
                except Exception:
                    logger.exception("WebSocket 会话复核服务异常")
                    await connection.close(code=INTERNAL_ERROR, reason="WebSocket 服务异常")
                    return
                logger.debug(
                    "WebSocket 会话复核通过 connection_id=%s user_id=%s",
                    connection.id,
                    principal.user_id,
                )
                next_auth_check = loop.time() + options.auth_check_interval
                continue

            # 收消息最多等到"该复核了"或者"令牌该过期了"，取近的那个。不设上限的话，一条
            # 安静的连接会一直卡在 receive 里，令牌过期和登出都发现不了。
            timeout = min(expires_in, next_auth_check - loop.time())
            try:
                event = await asyncio.wait_for(websocket.receive(), timeout=timeout)
            except TimeoutError:
                # 没等到消息不是错，回到循环顶上去做那两项检查
                continue

            if event["type"] == "websocket.disconnect":
                raise WebSocketDisconnect(
                    code=event.get("code", 1000),
                    reason=event.get("reason"),
                )
            if event.get("bytes") is not None:
                # 对齐 Spring AbstractWebSocketHandler 的空实现：忽略，不转发，也不关闭连接。
                logger.debug(
                    "忽略 WebSocket 二进制消息 connection_id=%s user_id=%s",
                    connection.id,
                    principal.user_id,
                )
                continue
            message = event.get("text")
            if message is None:
                continue
            if not await _handle_text_message(
                connection,
                message,
                dept_id=principal.dept_id,
                dispatcher=dispatcher,
                max_message_size=options.max_message_size,
            ):
                return
    except WebSocketDisconnect:
        pass
    except (TimeoutError, OutboundBufferFull):
        logger.warning(
            "WebSocket 客户端接收过慢 connection_id=%s user_id=%s",
            connection.id,
            principal.user_id,
        )
        await connection.close(code=TRY_AGAIN_LATER, reason="客户端接收速度过慢")
    except Exception:
        logger.exception(
            "WebSocket 传输异常 connection_id=%s user_id=%s",
            connection.id,
            principal.user_id,
        )
        await connection.close(code=INTERNAL_ERROR, reason="WebSocket 传输异常")
    finally:
        await registry.disconnect(connection)
        logger.info(
            "WebSocket 已断开 connection_id=%s user_id=%s 该用户剩余连接数=%d 本机总连接数=%d",
            connection.id,
            principal.user_id,
            await registry.connection_count(principal.user_id),
            await registry.connection_count(),
        )


async def _handle_text_message(
    connection: ManagedConnection,
    # 原始文本帧，还没解析。大小检查要在解析和记日志之前做。
    message: str,
    *,
    # 审计列 create_dept 要它。连接自己不带，从 principal 传进来。
    dept_id: int | None,
    dispatcher: InboundDispatcher,
    # 超过就关连接。逐条传而不是整个 options：这个函数只用得到这一项。
    max_message_size: int,
) -> bool:
    """处理一条文本消息，返回是否继续接收。返回 False 时连接已经关掉了。"""
    size = len(message.encode())
    if size > max_message_size:
        # 先判大小再记日志，反过来的话一条超限的大消息会被完整写进日志，然后才被拒绝
        logger.warning(
            "WebSocket 消息超过大小限制 connection_id=%s user_id=%s bytes=%s",
            connection.id,
            connection.user_id,
            size,
        )
        await connection.close(code=MESSAGE_TOO_BIG, reason="消息超过大小限制")
        return False
    # 心跳判断排在业务日志之前。它每条连接每几十秒来一次，记成 INFO 会把真正的业务消息
    # 淹掉：100 条连接就是每分钟上百行。查心跳通不通把这个 logger 开到 DEBUG。
    #
    # 走纯文本不走信封：套一层 JSON 只是白烧带宽和解析。
    if message == PING:
        logger.debug(
            "收到 WebSocket 心跳 connection_id=%s user_id=%s",
            connection.id,
            connection.user_id,
        )
        await connection.send_text(PONG)
        return True
    # 只记长度不记内容。消息体里可能有令牌、密码，落进日志就是明文，operlog 那套按子串
    # 脱敏的机制在这条链路上是不生效的。
    logger.info(
        "收到 WebSocket 文本消息 connection_id=%s user_id=%s bytes=%s",
        connection.id,
        connection.user_id,
        size,
    )
    command = _decode(message)
    if command is None:
        logger.info(
            "上行消息形状不对 connection_id=%s user_id=%s",
            connection.id,
            connection.user_id,
        )
        await connection.send_text(
            encode_message(
                MESSAGE_ERROR,
                code=str(HTTPStatus.BAD_REQUEST),
                msg="WebSocket 消息必须是带 type 的 JSON 对象",
            )
        )
        return True

    async def reply(
        data: object = None,
        *,
        message_type: str | None = None,
        code: str = Code.SUCCESS,
        msg: str = "ok",
    ) -> None:
        """只发回这一条连接。闭在这里而不是挂在 connection 上：发给别人要先过授权，
        不该顺手就能拿到。

        回执类型默认是命令类型加 ".result"，由这里统一拼 —— 让每个处理器自己声明一遍的话，
        总会有一个写成别的形状，而前端那边是按后缀规则匹配的。
        """
        await connection.send_text(
            encode_message(
                message_type or command.type + RESULT_SUFFIX,
                data,
                code=code,
                msg=msg,
                request_id=command.id,
            )
        )

    try:
        await dispatcher.dispatch(
            InboundMessage(
                type=command.type,
                request_id=command.id,
                user_id=connection.user_id,
                tenant_id=connection.tenant_id,
                dept_id=dept_id,
                connection_id=connection.id,
                data=command.data,
                reply=reply,
            )
        )
    except UnsupportedMessageType:
        # 客户端发了一种没人认领的消息。这是客户端的问题，回一条 400 让它自己看，别断连接：
        # 前端通常同时挂着通知和别的能力，为一条发错的消息把整条连接踢掉是过度反应。
        logger.info(
            "未登记的上行消息类型 connection_id=%s user_id=%s type=%s 已登记=%s",
            connection.id,
            connection.user_id,
            command.type,
            dispatcher.types(),
        )
        await reply(
            message_type=MESSAGE_ERROR,
            code=str(HTTPStatus.BAD_REQUEST),
            msg="不支持的消息类型",
        )
    except ConnectionSendError:
        # 发不出去是这条连接本身的问题，交给外层按慢客户端 / 已关闭处理，不要在这里咽掉
        raise
    except Exception:
        # 一条消息处理失败不该断开连接：前端会当成网络故障并进入重连退避，而真正的原因
        # 只在服务端日志里。这里只有这一条消息失败，连接继续可用。
        logger.exception(
            "上行消息处理失败 connection_id=%s user_id=%s type=%s",
            connection.id,
            connection.user_id,
            command.type,
        )
        await reply(
            message_type=MESSAGE_ERROR,
            code=str(HTTPStatus.INTERNAL_SERVER_ERROR),
            msg="消息处理失败",
        )
    return True


def _decode(message: str) -> InboundCommand | None:
    """把一帧文本解析成上行信封，形状不对返回 None。

    三种失败（不是 JSON、不是对象、没有 type）合成一个 None：对客户端来说都是"这条消息
    服务端读不懂"，分开回三种文案只会让前端多写两个分支。真正的原因在下面那条日志里。
    """
    try:
        return InboundCommand.model_validate_json(message)
    except ValidationError:
        return None
