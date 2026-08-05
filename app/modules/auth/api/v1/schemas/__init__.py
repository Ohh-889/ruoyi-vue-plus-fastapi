"""v1 的对外契约。改这个包里任何一个文件就是在改 API 兼容性。

登录这几个接口的字段名是驼峰，对齐前端 skyroc-admin 的 `Api.Auth`：它把表单对象直接发过来
（`{ userName, password }`），也直接按 `token` / `refreshToken` / `userId` 取值，中间没有任何
大小写转换。Python 这边仍然写蛇形，靠 Field(alias=...) 换。

注册接口是蛇形，因为它没有现成的前端契约，当时对齐的是 RuoYi RegisterBody。两套刻意不统一：
把哪一边改成另一边都是单方面破坏一个已经在用的调用方。

这些类型不出这个包。用例收发的是 `credentials/` / `registration.py` / `online.py` 里的内部
类型，两边靠请求体上的 `to_*()` 和响应体上的 `from_*()` 接起来。出 v2 时新建一个
`api/v2/schemas/` 就够了，`service.py` 一行不用动。

一个契约一个文件。登录那几个变体（`password_login_request.py` / `email_login_request.py`）
共用 `login_request_base.py`，而**支持哪几种登录方式由 `login_request.py` 那个联合决定** ——
加一个变体文件不等于加一种登录方式，还得回到联合里加成员。

包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。
"""

from app.modules.auth.api.v1.schemas.email_code_request import EmailCodeRequest
from app.modules.auth.api.v1.schemas.email_login_request import EmailLoginRequest
from app.modules.auth.api.v1.schemas.login_request import LoginRequest
from app.modules.auth.api.v1.schemas.login_request_base import LoginRequestBase
from app.modules.auth.api.v1.schemas.login_tenant_response import (
    LoginTenantOption,
    LoginTenantResponse,
)
from app.modules.auth.api.v1.schemas.login_token_response import LoginTokenResponse
from app.modules.auth.api.v1.schemas.online_query import OnlineQuery
from app.modules.auth.api.v1.schemas.password_login_request import PasswordLoginRequest
from app.modules.auth.api.v1.schemas.refresh_token_request import RefreshTokenRequest
from app.modules.auth.api.v1.schemas.register_request import RegisterRequest
from app.modules.auth.api.v1.schemas.register_response import RegisterResponse
from app.modules.auth.api.v1.schemas.sms_code_request import SmsCodeRequest
from app.modules.auth.api.v1.schemas.sms_login_request import SmsLoginRequest
from app.modules.auth.api.v1.schemas.user_info_response import UserInfoResponse
from app.modules.auth.api.v1.schemas.user_online import UserOnline

__all__ = [
    "EmailCodeRequest",
    "EmailLoginRequest",
    "LoginRequest",
    "LoginRequestBase",
    "LoginTenantOption",
    "LoginTenantResponse",
    "LoginTokenResponse",
    "OnlineQuery",
    "PasswordLoginRequest",
    "RefreshTokenRequest",
    "RegisterRequest",
    "RegisterResponse",
    "SmsCodeRequest",
    "SmsLoginRequest",
    "UserInfoResponse",
    "UserOnline",
]
