"""新增客户端的请求体。修改在它基础上加一个 id，见 `client_update_request.py`。"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.client.constants import (
    CLIENT_KEY_MAX_LENGTH,
    CLIENT_SECRET_MAX_LENGTH,
    DEFAULT_ACTIVE_TIMEOUT_SECONDS,
    DEFAULT_TOKEN_TIMEOUT_SECONDS,
    DEVICE_TYPE_MAX_LENGTH,
    GRANT_TYPE_MAX_LENGTH,
    GRANT_TYPE_PATTERN,
    GRANT_TYPE_SEPARATOR,
    MAX_GRANT_TYPES,
    MAX_TIMEOUT_SECONDS,
    MIN_TIMEOUT_SECONDS,
)
from app.modules.client.service import ClientDraft
from app.shared.enums import Status

# 一种登录方式的名字。分隔符和空白必须挡在这里：混进去之后存下来的那一行会被切成谁也匹配不上
# 的碎片，而且只有登录时才发现。
GrantType = Annotated[str, Field(pattern=GRANT_TYPE_PATTERN, max_length=32)]


class ClientSaveRequest(BaseModel):
    """新增客户端的请求体，对应 RuoYi SysClientBo。

    不收 `clientId`：那一串由服务端按 key 和秘钥算出来，让调用方指定的话，两个端可以拿同一个
    client_id 登录，登录时取到哪一行全看数据库的心情。
    """

    model_config = ConfigDict(populate_by_name=True)

    client_key: str = Field(
        alias="clientKey",
        min_length=1,
        max_length=CLIENT_KEY_MAX_LENGTH,
        description="客户端key",
    )
    client_secret: str = Field(
        alias="clientSecret",
        min_length=1,
        max_length=CLIENT_SECRET_MAX_LENGTH,
        description="客户端秘钥",
    )
    grant_type_list: list[GrantType] = Field(
        alias="grantTypeList",
        min_length=1,
        max_length=MAX_GRANT_TYPES,
        description="授权类型，如 password / sms / social",
    )
    device_type: str | None = Field(
        None, alias="deviceType", max_length=DEVICE_TYPE_MAX_LENGTH, description="设备类型"
    )
    active_timeout: int = Field(
        DEFAULT_ACTIVE_TIMEOUT_SECONDS,
        alias="activeTimeout",
        ge=MIN_TIMEOUT_SECONDS,
        le=MAX_TIMEOUT_SECONDS,
        description="token活跃超时时间，秒；-1 表示不过期",
    )
    timeout: int = Field(
        DEFAULT_TOKEN_TIMEOUT_SECONDS,
        ge=MIN_TIMEOUT_SECONDS,
        le=MAX_TIMEOUT_SECONDS,
        description="token固定超时时间，秒；-1 表示不过期",
    )
    status: Status = Field(Status.NORMAL, description="状态（0正常 1停用）")

    @model_validator(mode="after")
    def _validate_grant_types_fit(self) -> ClientSaveRequest:
        """拼起来要装得进 grant_type 列，超了 MySQL 严格模式下是一条写不进去的 INSERT。"""
        if len(GRANT_TYPE_SEPARATOR.join(self._unique_grant_types())) > GRANT_TYPE_MAX_LENGTH:
            raise ValueError(f"授权类型拼接后不能超过 {GRANT_TYPE_MAX_LENGTH} 个字符")
        return self

    def _unique_grant_types(self) -> tuple[str, ...]:
        """去重并保持提交顺序。重复项存进去只会让那一列变长，切开之后还是同一种登录方式。"""
        return tuple(dict.fromkeys(self.grant_type_list))

    def to_draft(self) -> ClientDraft:
        return ClientDraft(
            client_key=self.client_key,
            client_secret=self.client_secret,
            grant_types=self._unique_grant_types(),
            device_type=self.device_type,
            active_timeout=self.active_timeout,
            timeout=self.timeout,
            status=self.status,
        )
