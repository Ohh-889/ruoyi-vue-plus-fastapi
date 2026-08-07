"""修改客户端状态的请求体。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.client.constants import CLIENT_ID_MAX_LENGTH
from app.shared.enums import Status


class ClientStatusRequest(BaseModel):
    """`PUT /system/client/changeStatus` 的请求体。

    定位用的是 `clientId` 而不是主键，和 RuoYi 的 `updateClientStatus` 一致：管理页那一列开关
    发的就是这个字段。
    """

    model_config = ConfigDict(populate_by_name=True)

    client_id: str = Field(
        alias="clientId",
        min_length=1,
        max_length=CLIENT_ID_MAX_LENGTH,
        description="客户端id",
    )
    status: Status = Field(description="状态（0正常 1停用）")
