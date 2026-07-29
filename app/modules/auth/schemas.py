"""对外契约。改这个文件就是在改 API 兼容性。

登录这几个接口的字段名是驼峰，对齐前端 skyroc-admin 的 `Api.Auth`：它把表单对象直接发过来
（`{ userName, password }`），也直接按 `token` / `refreshToken` / `userId` 取值，中间没有任何
大小写转换。Python 这边仍然写蛇形，靠 Field(alias=...) 换。

注册接口是蛇形，因为它没有现成的前端契约，当时对齐的是 RuoYi RegisterBody。两套刻意不统一：
把哪一边改成另一边都是单方面破坏一个已经在用的调用方。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.security import MAX_PASSWORD_BYTES
from app.infra.db.tenant import DEFAULT_TENANT_ID
from app.modules.auth.constants import (
    CLIENT_ID_MAX_LENGTH,
    GRANT_TYPE_MAX_LENGTH,
    LOGIN_PASSWORD_MAX_LENGTH,
    LOGIN_USERNAME_MAX_LENGTH,
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    USERNAME_MAX_LENGTH,
    USERNAME_MIN_LENGTH,
    USERNAME_PATTERN,
)
from app.modules.auth.session import AuthSession


class LoginRequest(BaseModel):
    """POST /auth/login 的请求体。"""

    # 蛇形字段名也收，服务端自己拼请求体时不用记别名
    model_config = ConfigDict(populate_by_name=True)

    username: str = Field(
        alias="userName",
        max_length=LOGIN_USERNAME_MAX_LENGTH,
        description="账号",
    )
    password: str = Field(max_length=LOGIN_PASSWORD_MAX_LENGTH, description="密码明文")
    # 必填，和 RuoYi LoginBody 一致。给默认值的话，新接进来的端不传就会被当成 PC 端，
    # 而"这次登录是从哪个端来的"正是这两个字段唯一的用处。
    client_id: str = Field(
        alias="clientId",
        min_length=1,
        max_length=CLIENT_ID_MAX_LENGTH,
        description="客户端 id，对应 sys_client.client_id",
    )
    grant_type: str = Field(
        alias="grantType",
        min_length=1,
        max_length=GRANT_TYPE_MAX_LENGTH,
        description="授权类型，本接口只认 password",
    )
    code: str | None = Field(None, description="图形验证码的答案，验证码关闭时不用传")
    uuid: str | None = Field(None, description="GET /auth/code 返回的 uuid，验证码关闭时不用传")
    tenant_id: str = Field(
        DEFAULT_TENANT_ID,
        alias="tenantId",
        max_length=20,
        description="租户编号，不传落在默认租户 000000 下",
    )


class RefreshTokenRequest(BaseModel):
    """POST /auth/refreshToken 的请求体。"""

    model_config = ConfigDict(populate_by_name=True)

    refresh_token: str = Field(alias="refreshToken", description="登录时拿到的刷新令牌")


class LoginTokenResponse(BaseModel):
    """登录和续签的响应体，对齐前端 Api.Auth.LoginToken。"""

    model_config = ConfigDict(populate_by_name=True)

    token: str = Field(description="访问令牌，之后每个请求放进 Authorization: Bearer")
    refresh_token: str = Field(
        alias="refreshToken",
        description="刷新令牌，访问令牌过期时拿它换一对新的。只能用一次，用过即作废",
    )
    # 不给这两个的话，客户端只能等一次 401 才知道该续签了：每张令牌过期都要多赔上一个往返，
    # 而且那个失败的请求还得重放。RuoYi 的 expire_in 就是干这个的。
    expires_in: int = Field(
        alias="expiresIn",
        description="访问令牌还有多少秒过期，客户端可以据此提前续签",
    )
    refresh_expires_in: int = Field(
        alias="refreshExpiresIn",
        description="刷新令牌还有多少秒过期，到期前没续过签就要重新登录",
    )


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


class RegisterRequest(BaseModel):
    """POST /auth/register 的请求体。"""

    tenant_id: str = Field(
        DEFAULT_TENANT_ID,
        max_length=20,
        description="租户编号，不传落在默认租户 000000 下",
    )
    username: str = Field(
        min_length=USERNAME_MIN_LENGTH,
        max_length=USERNAME_MAX_LENGTH,
        pattern=USERNAME_PATTERN,
        description="账号，字母开头，只能用字母、数字、下划线和连字符",
    )
    password: str = Field(
        min_length=PASSWORD_MIN_LENGTH,
        max_length=PASSWORD_MAX_LENGTH,
        description="密码明文，服务端哈希后存储",
    )
    code: str | None = Field(None, description="图形验证码的答案，验证码关闭时不用传")
    uuid: str | None = Field(None, description="GET /auth/code 返回的 uuid，验证码关闭时不用传")

    @field_validator("password")
    @classmethod
    def password_fits_bcrypt(cls, value: str) -> str:
        """bcrypt 只认前 72 字节，超了直接抛错。

        字符数管不住这条：30 个汉字是 90 字节。不在这里拦，注册接口会 500，或者（换个哈希
        实现）写出一个存得进去却永远登不进来的账号。
        """
        if len(value.encode()) > MAX_PASSWORD_BYTES:
            raise ValueError(f"密码超过 {MAX_PASSWORD_BYTES} 字节")
        return value


class RegisterResponse(BaseModel):
    """注册成功后返回的账号信息。注册不发令牌，前端拿到之后跳登录页。"""

    user_id: int = Field(description="新账号的用户 ID")
    username: str = Field(description="新账号的账号名")
