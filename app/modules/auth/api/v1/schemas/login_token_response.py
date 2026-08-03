"""登录和续签共用的响应体。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.auth.session import IssuedTokens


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

    @classmethod
    def from_tokens(cls, tokens: IssuedTokens) -> LoginTokenResponse:
        # 对外叫 token，用例里叫 access_token：那边要和 refresh_token 对称才读得出是两张。
        return cls(
            token=tokens.access_token,
            refresh_token=tokens.refresh_token,
            expires_in=tokens.expires_in,
            refresh_expires_in=tokens.refresh_expires_in,
        )
