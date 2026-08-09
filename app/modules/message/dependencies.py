"""装配：把上行命令接到本模块的用例上，并把投递绑到实时推送上。全模块唯一一处。

放模块根上而不是 `api/deps.py`：本模块没有 HTTP 接口。
"""

from __future__ import annotations

import structlog

from app.infra.db import get_session_factory
from app.infra.realtime import get_dispatcher, send_to_all, send_to_users
from app.modules.message.constants import BROADCAST_CREATED, DIRECT_CREATED
from app.modules.message.handlers import register_handlers
from app.modules.message.service import MessageService
from app.modules.user.authority import get_user_authority

logger = structlog.get_logger(__name__)


class _SuperAdminGate:
    """群发的超管判定，每次判定自己开一个短会话。

    不用 `Depends` 把 UserAuthority 注进来：WebSocket 的依赖在**连接建立时**解析一次，注进来
    的会话会跟着这条连接活几个小时，几十条长连接就能把连接池耗光。群发本来就少，判定时才开
    会话、用完就还。
    """

    async def is_super_admin(self, user_id: int) -> bool:
        async with get_session_factory()() as session:
            return await get_user_authority(session).is_super_admin(user_id)


async def _publish_direct(recipients: list[int], payload: object) -> int:
    """定向投递，绑上本模块的下行类型。

    类型在这里绑而不是让用例传：用例不该知道线上协议长什么样，换一种传输或者改类型名不用
    动业务规则。
    """
    return await send_to_users(recipients, payload, message_type=DIRECT_CREATED)


async def _broadcast(payload: object, *, tenant_id: str) -> int:
    """群发。`tenant_id` 没有默认值 —— 漏传就是所有租户都收得到。"""
    return await send_to_all(payload, message_type=BROADCAST_CREATED, tenant_id=tenant_id)


def register_message_handlers() -> None:
    """把本模块的上行命令登记进路由表。

    在启动时调一次（`app/main.py`）。调两次会撞上 `DuplicateHandler` —— 那是故意的，
    重复登记意味着有一处装配是多余的。
    """
    service = MessageService(_publish_direct, _broadcast, _SuperAdminGate())
    dispatcher = get_dispatcher()
    register_handlers(dispatcher, service)
    logger.info("实时消息模块已装配", inbound_types=dispatcher.types())
