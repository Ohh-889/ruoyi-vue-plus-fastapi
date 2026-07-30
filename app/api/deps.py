"""共享的 FastAPI 依赖。"""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.db import session_scope
from app.infra.mail import Mailer, get_mailer
from app.infra.redis import PrefixedRedis, get_redis_client
from app.infra.websocket import WebSocketConnectionManager, get_websocket_manager, publish_message
from app.infra.websocket.handler import MessagePublisher


def get_redis() -> PrefixedRedis:
    # 只是把单例包一层，好处是测试里可以用 app.dependency_overrides[get_redis] 换掉
    return get_redis_client()


def get_mailer_dep() -> Mailer:
    return get_mailer()


def get_manager() -> WebSocketConnectionManager:
    return get_websocket_manager()


def get_publisher() -> MessagePublisher:
    return publish_message


RedisDep = Annotated[PrefixedRedis, Depends(get_redis)]
MailerDep = Annotated[Mailer, Depends(get_mailer_dep)]
WebSocketManagerDep = Annotated[WebSocketConnectionManager, Depends(get_manager)]
PublisherDep = Annotated[MessagePublisher, Depends(get_publisher)]
# 拿到的会话没有自动提交，写完要自己 commit
SessionDep = Annotated[AsyncSession, Depends(session_scope)]
