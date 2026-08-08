"""共享的 FastAPI 依赖。"""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.db import session_scope
from app.infra.mail import Mailer, get_mailer
from app.infra.realtime import (
    ConnectionRegistry,
    InboundDispatcher,
    get_dispatcher,
    get_registry,
)
from app.infra.redis import PrefixedRedis, get_redis_client
from app.infra.sms import SmsSender, get_sms_sender


def get_redis() -> PrefixedRedis:
    # 只是把单例包一层，好处是测试里可以用 app.dependency_overrides[get_redis] 换掉
    return get_redis_client()


def get_mailer_dep() -> Mailer:
    return get_mailer()


def get_sms_sender_dep() -> SmsSender:
    return get_sms_sender()


def get_connection_registry() -> ConnectionRegistry:
    return get_registry()


def get_inbound_dispatcher() -> InboundDispatcher:
    return get_dispatcher()


RedisDep = Annotated[PrefixedRedis, Depends(get_redis)]
MailerDep = Annotated[Mailer, Depends(get_mailer_dep)]
SmsSenderDep = Annotated[SmsSender, Depends(get_sms_sender_dep)]
# WebSocket 和 SSE 共用这一张注册表
RegistryDep = Annotated[ConnectionRegistry, Depends(get_connection_registry)]
# 上行消息按 type 找处理器的路由表，处理器由各模块在启动时登记
DispatcherDep = Annotated[InboundDispatcher, Depends(get_inbound_dispatcher)]
# 拿到的会话没有自动提交，写完要自己 commit
SessionDep = Annotated[AsyncSession, Depends(session_scope)]
