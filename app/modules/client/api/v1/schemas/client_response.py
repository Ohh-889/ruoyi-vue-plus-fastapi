"""一个客户端的对外表示。列表、详情和写入的响应都是它。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import serialize_long
from app.modules.client.constants import GRANT_TYPE_SEPARATOR
from app.modules.client.service import ClientView


class ClientResponse(BaseModel):
    """一个客户端，对应 RuoYi SysClientVo。

    授权类型给两份：`grantType` 是库里存的那一串，`grantTypeList` 是切开之后的数组，管理页的
    多选框认后者。两份都回是 RuoYi 的形状，前端迁过来不用改。
    """

    model_config = ConfigDict(populate_by_name=True)

    id: int | str
    client_id: str | None = Field(None, alias="clientId")
    client_key: str | None = Field(None, alias="clientKey")
    client_secret: str | None = Field(None, alias="clientSecret")
    grant_type: str | None = Field(None, alias="grantType")
    grant_type_list: list[str] = Field(alias="grantTypeList")
    device_type: str | None = Field(None, alias="deviceType")
    active_timeout: int = Field(alias="activeTimeout")
    timeout: int
    status: str

    @classmethod
    def from_view(cls, view: ClientView) -> ClientResponse:
        return cls(
            id=serialize_long(view.id),
            client_id=view.client_id,
            client_key=view.client_key,
            client_secret=view.client_secret,
            grant_type=GRANT_TYPE_SEPARATOR.join(view.grant_types) or None,
            grant_type_list=view.grant_types,
            device_type=view.device_type,
            active_timeout=view.active_timeout,
            timeout=view.timeout,
            status=view.status,
        )
