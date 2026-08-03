"""对外契约。改这个文件就是在改 API 兼容性。

登录这几个接口的字段名是驼峰，对齐前端 skyroc-admin 的 `Api.Auth`：它把表单对象直接发过来
（`{ userName, password }`），也直接按 `token` / `refreshToken` / `userId` 取值，中间没有任何
大小写转换。Python 这边仍然写蛇形，靠 Field(alias=...) 换。

注册接口是蛇形，因为它没有现成的前端契约，当时对齐的是 RuoYi RegisterBody。两套刻意不统一：
把哪一边改成另一边都是单方面破坏一个已经在用的调用方。
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.pagination import PageQuery
from app.core.security import MAX_PASSWORD_BYTES
from app.infra.db.tenant import DEFAULT_TENANT_ID
from app.modules.auth.constants import (
    CLIENT_ID_MAX_LENGTH,
    EMAIL_CODE_MAX_LENGTH,
    EMAIL_MAX_LENGTH,
    EMAIL_PATTERN,
    LOGIN_PASSWORD_MAX_LENGTH,
    LOGIN_USERNAME_MAX_LENGTH,
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    USERNAME_MAX_LENGTH,
    USERNAME_MIN_LENGTH,
    USERNAME_PATTERN,
    GrantType,
)
from app.modules.auth.session import AuthSession


class LoginRequestBase(BaseModel):
    """所有登录方式都要带的字段：从哪个端来、进哪个租户。

    凭据部分各方式自己声明，见下面的变体。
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

    @property
    def identity(self) -> str:
        """这次登录说自己是谁，登录失败时记进登录日志。

        各方式填的东西不一样（账号名 / 邮箱 / 手机号），失败时又没有账号可查，所以由请求体
        自己回答。不是对外契约的一部分，只是个派生读法。
        """
        raise NotImplementedError


class PasswordLoginRequest(LoginRequestBase):
    """账号密码登录。"""

    grant_type: Literal[GrantType.PASSWORD] = Field(alias="grantType", description="授权类型")
    username: str = Field(
        alias="userName",
        max_length=LOGIN_USERNAME_MAX_LENGTH,
        description="账号",
    )
    password: str = Field(max_length=LOGIN_PASSWORD_MAX_LENGTH, description="密码明文")
    code: str | None = Field(None, description="图形验证码的答案，验证码关闭时不用传")
    uuid: str | None = Field(None, description="GET /auth/code 返回的 uuid，验证码关闭时不用传")

    @property
    def identity(self) -> str:
        return self.username


class EmailLoginRequest(LoginRequestBase):
    """邮箱验证码登录。没有图形验证码——邮件本身就是一次所有权验证。"""

    grant_type: Literal[GrantType.EMAIL] = Field(alias="grantType", description="授权类型")
    email: str = Field(
        pattern=EMAIL_PATTERN,
        max_length=EMAIL_MAX_LENGTH,
        description="账号绑定的邮箱",
    )
    email_code: str = Field(
        alias="emailCode",
        min_length=1,
        max_length=EMAIL_CODE_MAX_LENGTH,
        description="POST /auth/email/code 发到邮箱里的验证码",
    )

    @property
    def identity(self) -> str:
        return self.email


# 按 grantType 分派到对应的请求体。支持哪几种由这个联合的成员决定，没有第二处写着一份清单：
# 传别的值 pydantic 直接回 422，还会把认得的 tag 列在报错里。这是 RuoYi
# `SpringUtils.containsBean(grantType + "AuthStrategy")` 那句话的等价物，只不过发生在进
# 用例之前，而且 OpenAPI 里能看到每种方式各要哪些字段。
LoginRequest = Annotated[
    PasswordLoginRequest | EmailLoginRequest,
    Field(discriminator="grant_type"),
]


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


class OnlineQuery(PageQuery):
    """`GET /auth/online/all` 的查询条件，分页字段继承自 `PageQuery`。

    筛选条件必须和分页字段长在同一个模型上：FastAPI 只要看到端点还有别的查询参数，就会把
    这个模型当成一个名叫 query 的普通参数，然后报"缺少 query"——分页和筛选分成两个入参
    在 0.140 上直接 422。
    """

    model_config = ConfigDict(populate_by_name=True)

    # 两个别名跟着 RuoYi 的在线用户列表走，前端那张表的筛选框传的就是这两个名字。
    ip: str | None = Field(None, alias="ipaddr", max_length=128, description="按登录 IP 精确筛选")
    username: str | None = Field(
        None,
        alias="userName",
        max_length=LOGIN_USERNAME_MAX_LENGTH,
        description="按账号精确筛选",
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
