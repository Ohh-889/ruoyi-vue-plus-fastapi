"""上行命令的处理器，相当于 WebSocket 世界里的 controller。

传输层只保证交过来的是一个带 type 的 JSON 对象。"这个 type 的 data 长什么样"是对外契约，
"异常怎么变成前端认得的信封"是本模块的事 —— 两样都不能留在传输层，那里不该认识 recipients，
也不该认识 RecipientNotAllowed。

处理器里没有业务规则，只有解参、开上下文、调用例、转回执。规则在 `service.py`。
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from http import HTTPStatus

import structlog
from pydantic import BaseModel, Field, ValidationError

from app.core.exceptions import public_message_for, resolve_error_mapping
from app.core.tenant import tenant_scope
from app.infra.db.identity import Operator, operator_scope
from app.infra.realtime import InboundDispatcher, InboundHandler, InboundMessage
from app.infra.realtime.constants import MESSAGE_ERROR
from app.modules.message.constants import BROADCAST_SEND, DIRECT_SEND
from app.modules.message.exceptions import MessageError
from app.modules.message.service import MessageService

logger = structlog.get_logger(__name__)


class DirectSendPayload(BaseModel):
    """`message.direct.send` 的 data。"""

    # 收件人。空列表直接被这里拦掉：想群发就发 message.broadcast.send，两条命令的权限判定
    # 完全不同，靠"收件人为空"猜意图会让一次手滑的定向投递变成群发。
    recipients: list[int] = Field(min_length=1)
    # 消息内容，原样进信封。这一层不约束它的结构，那是发送方和接收方之间的约定。
    body: object


class BroadcastSendPayload(BaseModel):
    """`message.broadcast.send` 的 data。

    没有租户字段：范围固定是发送者自己的租户，接受客户端指定等于让人自己挑要广播给哪个租户。
    """

    body: object


def direct_send_handler(service: MessageService) -> InboundHandler:
    """把 `message.direct.send` 接到发送用例上。"""

    async def handle(message: InboundMessage) -> None:
        payload = _parse(DirectSendPayload, message)
        if payload is None:
            await message.reply(
                message_type=MESSAGE_ERROR,
                code=str(HTTPStatus.BAD_REQUEST),
                msg="需要 recipients 和 body 字段",
            )
            return
        async with _rejection_to_reply(message):
            async with _data_scope(message):
                message_id = await service.send(message.user_id, payload.recipients, payload.body)
            await message.reply({"message_id": message_id})

    return handle


def broadcast_send_handler(service: MessageService) -> InboundHandler:
    """把 `message.broadcast.send` 接到群发用例上。"""

    async def handle(message: InboundMessage) -> None:
        payload = _parse(BroadcastSendPayload, message)
        if payload is None:
            await message.reply(
                message_type=MESSAGE_ERROR,
                code=str(HTTPStatus.BAD_REQUEST),
                msg="需要 body 字段",
            )
            return
        async with _rejection_to_reply(message):
            async with _data_scope(message):
                message_id = await service.broadcast_to_tenant(
                    message.user_id, message.tenant_id, payload.body
                )
            await message.reply({"message_id": message_id})

    return handle


def register_handlers(dispatcher: InboundDispatcher, service: MessageService) -> None:
    """把本模块的上行命令登记进路由表。启动时调一次。"""
    dispatcher.register(DIRECT_SEND, direct_send_handler(service))
    dispatcher.register(BROADCAST_SEND, broadcast_send_handler(service))


def _parse[P: BaseModel](model: type[P], message: InboundMessage) -> P | None:
    """解 data，形状不对返回 None。"""
    try:
        return model.model_validate(message.data)
    except ValidationError:
        # 只记键名不记值：消息体里可能有令牌或密码，operlog 那套按子串脱敏在这条链路上
        # 不生效。
        logger.info(
            "上行消息不符合约定",
            connection_id=message.connection_id,
            message_type=message.type,
            keys=sorted(message.data),
        )
        return None


@asynccontextmanager
async def _data_scope(message: InboundMessage) -> AsyncGenerator[None]:
    """补上数据层上下文。

    长连接不是请求，没人替它设租户和操作者。漏了这一步，用例里的查询一个租户条件都不补，
    写入的审计列也是空的。用 scope 而不是 set_*：这条接收循环整个连接期间只有一个 task，
    不复位会把上一条消息的身份留给下一条。

    只罩住用例，不罩住回执：回执只是往这条连接写一段文本，不查库。
    """
    operator = Operator(user_id=message.user_id, dept_id=message.dept_id)
    with tenant_scope(message.tenant_id), operator_scope(operator):
        yield


@asynccontextmanager
async def _rejection_to_reply(message: InboundMessage) -> AsyncGenerator[None]:
    """把本模块的业务异常转成前端认得的错误信封。

    没登记映射的照常上抛，由传输层记 exception 并回一条 500。静默编一个好看的错误码会把
    "忘了登记"藏成一次正常响应。
    """
    try:
        yield
    except MessageError as exc:
        mapping = resolve_error_mapping(exc)
        if mapping is None:
            raise
        logger.info("上行消息被拒绝", connection_id=message.connection_id, reason=str(exc))
        await message.reply(
            message_type=MESSAGE_ERROR,
            code=mapping.business_code,
            msg=public_message_for(exc, mapping),
        )
