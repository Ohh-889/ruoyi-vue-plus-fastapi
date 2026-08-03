"""装配：把 service 需要的东西接上，并把配置读成参数。全模块唯一一处。"""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated

from fastapi import Depends

from app.api.deps import RedisDep, SmsSenderDep
from app.config import get_settings
from app.modules.smscode.repository import SmsCodeRepository
from app.modules.smscode.service import SmsCodeService


def _ttl() -> timedelta:
    return timedelta(minutes=get_settings().sms_code_expire_minutes)


def _resend_interval() -> timedelta:
    return timedelta(seconds=get_settings().sms_code_resend_seconds)


def get_sms_code_repository(redis: RedisDep) -> SmsCodeRepository:
    return SmsCodeRepository(redis, ttl=_ttl(), resend_interval=_resend_interval())


def get_sms_code_service(
    repository: Annotated[SmsCodeRepository, Depends(get_sms_code_repository)],
    sender: SmsSenderDep,
) -> SmsCodeService:
    return SmsCodeService(
        repository,
        sender,
        template_id=get_settings().sms_login_template_id,
        ttl=_ttl(),
        resend_interval=_resend_interval(),
    )


SmsCodeServiceDep = Annotated[SmsCodeService, Depends(get_sms_code_service)]
