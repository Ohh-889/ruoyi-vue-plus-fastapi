"""装配：把 service 需要的东西接上，并把配置读成参数。全模块唯一一处。"""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated

from fastapi import Depends

from app.api.deps import MailerDep, RedisDep
from app.config import get_settings
from app.modules.emailcode.repository import EmailCodeRepository
from app.modules.emailcode.service import EmailCodeService


def _ttl() -> timedelta:
    return timedelta(minutes=get_settings().email_code_expire_minutes)


def _resend_interval() -> timedelta:
    return timedelta(seconds=get_settings().email_code_resend_seconds)


def get_email_code_repository(redis: RedisDep) -> EmailCodeRepository:
    return EmailCodeRepository(redis, ttl=_ttl(), resend_interval=_resend_interval())


def get_email_code_service(
    repository: Annotated[EmailCodeRepository, Depends(get_email_code_repository)],
    mailer: MailerDep,
) -> EmailCodeService:
    return EmailCodeService(repository, mailer, ttl=_ttl(), resend_interval=_resend_interval())


EmailCodeServiceDep = Annotated[EmailCodeService, Depends(get_email_code_service)]
