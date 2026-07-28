"""在线会话的对外视图。

RuoYi 的 SysUserOnline 不是数据库实体，而是从 Redis 会话复制出来的在线用户信息。token_id
在本项目中只表示不透明的会话标识，不能存放或返回可直接用于认证的 Bearer 令牌明文。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class UserOnline(BaseModel):
    """一条当前在线会话记录。"""

    model_config = ConfigDict(populate_by_name=True)

    token_id: str = Field(alias="tokenId", description="不透明的会话标识")
    dept_name: str | None = Field(None, alias="deptName", description="部门名称")
    username: str = Field(alias="userName", description="用户账号")
    client_key: str | None = Field(None, alias="clientKey", description="客户端标识")
    device_type: str | None = Field(None, alias="deviceType", description="设备类型")
    ip_address: str | None = Field(None, alias="ipaddr", description="登录IP地址")
    login_location: str | None = Field(None, alias="loginLocation", description="登录地址")
    browser: str | None = Field(None, description="浏览器类型")
    os: str | None = Field(None, description="操作系统")
    login_time: int = Field(alias="loginTime", description="登录时间，Unix毫秒时间戳")
