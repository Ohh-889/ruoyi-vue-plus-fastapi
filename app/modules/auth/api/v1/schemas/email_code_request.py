"""`POST /auth/email/code` 的请求体。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.infra.db.tenant import DEFAULT_TENANT_ID
from app.modules.auth.constants import EMAIL_MAX_LENGTH, EMAIL_PATTERN


class EmailCodeRequest(BaseModel):
    """POST /auth/email/code 的请求体。"""

    model_config = ConfigDict(populate_by_name=True)

    email: str = Field(
        pattern=EMAIL_PATTERN,
        max_length=EMAIL_MAX_LENGTH,
        description="收验证码的邮箱，必须是某个账号绑定的地址",
    )
    tenant_id: str = Field(
        DEFAULT_TENANT_ID,
        alias="tenantId",
        max_length=20,
        description="租户编号，不传按默认租户 000000 找账号",
    )
