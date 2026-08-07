"""修改客户端的请求体。"""

from __future__ import annotations

from pydantic import Field

from app.modules.client.api.v1.schemas.client_save_request import ClientSaveRequest


class ClientUpdateRequest(ClientSaveRequest):
    """新增那份加一个 id。继承是为了让两个请求体的字段一起变，分开写会漏。

    照旧不收 `clientId`：那一串在新增时定下来就不再变，见 `ClientAdminService.update`。
    """

    id: int = Field(gt=0, description="主键")
