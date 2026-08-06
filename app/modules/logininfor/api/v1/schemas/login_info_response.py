"""一条登录日志的对外表示。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import format_datetime, serialize_long
from app.modules.logininfor.service import LoginInfoView


class LoginInfoResponse(BaseModel):
    """一条登录日志，对应 RuoYi SysLogininforVo。

    不带 `tenantId`：调用方只看得到自己租户的记录，回一列常量没有信息量，而超管跨租户查这张
    表的能力本来就没开。
    """

    model_config = ConfigDict(populate_by_name=True)

    info_id: int | str = Field(alias="infoId")
    user_name: str = Field(alias="userName")
    client_key: str = Field(alias="clientKey")
    device_type: str = Field(alias="deviceType")
    status: str
    ipaddr: str
    login_location: str = Field(alias="loginLocation")
    browser: str
    os: str
    msg: str
    login_time: str | None = Field(None, alias="loginTime")

    @classmethod
    def from_view(cls, view: LoginInfoView) -> LoginInfoResponse:
        return cls(
            info_id=serialize_long(view.id),
            user_name=view.user_name,
            client_key=view.client_key,
            device_type=view.device_type,
            status=view.status,
            ipaddr=view.ipaddr,
            login_location=view.login_location,
            browser=view.browser,
            os=view.os,
            msg=view.msg,
            login_time=format_datetime(view.login_time),
        )
