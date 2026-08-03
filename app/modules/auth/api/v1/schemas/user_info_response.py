"""`GET /auth/getUserInfo` 的响应体。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.auth.session import AuthSession


class UserInfoResponse(BaseModel):
    """GET /auth/getUserInfo 的响应体，对齐前端 Api.Auth.UserInfo。"""

    model_config = ConfigDict(populate_by_name=True)

    # 字符串不是整数：前端 UserInfo.userId 声明的就是 string，而且雪花 id 有 19 位，
    # 走 JSON 到了 JavaScript 会掉精度。
    user_id: str = Field(alias="userId", description="用户 ID")
    username: str = Field(alias="userName", description="账号")
    nickname: str = Field(description="昵称，给界面显示用")
    roles: list[str] = Field(
        default_factory=list, description="角色标识列表。角色模块还没做，目前恒为空"
    )
    buttons: list[str] = Field(
        default_factory=list, description="按钮权限标识列表。菜单模块还没做，目前恒为空"
    )

    @classmethod
    def from_session(cls, session: AuthSession) -> UserInfoResponse:
        return cls(
            user_id=str(session.user_id),
            username=session.username,
            nickname=session.nickname,
        )
