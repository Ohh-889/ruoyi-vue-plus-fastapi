"""所有登录方式共有的请求字段。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.infra.db.tenant import DEFAULT_TENANT_ID
from app.modules.auth.constants import CLIENT_ID_MAX_LENGTH
from app.modules.auth.credentials import LoginCredentials


class LoginRequestBase(BaseModel):
    """所有登录方式都要带的字段：从哪个端来、进哪个租户。

    凭据部分各方式自己声明，见同目录下的各个变体。
    """

    # 蛇形字段名也收，服务端自己拼请求体时不用记别名
    model_config = ConfigDict(populate_by_name=True)

    # 必填，和 RuoYi LoginBody 一致。给默认值的话，新接进来的端不传就会被当成 PC 端，
    # 而"这次登录是从哪个端来的"正是这个字段唯一的用处。
    client_id: str = Field(
        alias="clientId",
        min_length=1,
        max_length=CLIENT_ID_MAX_LENGTH,
        description="客户端 id，对应 sys_client.client_id",
    )
    tenant_id: str = Field(
        DEFAULT_TENANT_ID,
        alias="tenantId",
        max_length=20,
        description="租户编号，不传落在默认租户 000000 下",
    )

    def to_credentials(self) -> LoginCredentials:
        """翻成用例认得的凭据，各变体自己实现。

        这个方法是本包和 `service.py` 之间唯一的接触面。有了它，改对外契约（加字段、换别名、
        出 v2）碰不到登录流程，改登录流程也碰不到已经发出去的契约。
        """
        raise NotImplementedError
