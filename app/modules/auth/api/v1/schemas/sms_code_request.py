"""`POST /auth/sms/code` 的请求体。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.infra.db.tenant import DEFAULT_TENANT_ID
from app.modules.auth.constants import PHONE_LENGTH, PHONE_PATTERN


class SmsCodeRequest(BaseModel):
    """POST /auth/sms/code 的请求体。"""

    model_config = ConfigDict(populate_by_name=True)

    phone: str = Field(
        pattern=PHONE_PATTERN,
        max_length=PHONE_LENGTH,
        description="收验证码的手机号，必须是某个账号绑定的号码",
    )
    tenant_id: str = Field(
        DEFAULT_TENANT_ID,
        alias="tenantId",
        max_length=20,
        description="租户编号，不传按默认租户 000000 找账号",
    )
