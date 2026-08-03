"""各登录方式认人时要的东西。

和 `api/v1/schemas/` 里的请求体是两样东西，因为它们变的理由不一样：请求体跟着对外契约走，
字段名是驼峰、只能向后兼容、发 v2 时会有第二份；凭据跟着"认人要什么"走。用请求体当凭据的
话，`AuthService` 和所有策略都长在 v1 的契约上，v2 一来两条路要各写一遍登录流程。

字段名因此也不必跟着契约。图形验证码那两个在请求体里叫 `uuid` / `code`（对齐 RuoYi），
到了这里是 `captcha_id` / `captcha_answer`。

一种方式一个模块，和 `strategies/` 一一对应，共同的形状在 `base.py`。

包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。
"""

from app.modules.auth.credentials.base import LoginCredentials
from app.modules.auth.credentials.email import EmailCredentials
from app.modules.auth.credentials.password import PasswordCredentials
from app.modules.auth.credentials.sms import SmsCredentials

__all__ = [
    "EmailCredentials",
    "LoginCredentials",
    "PasswordCredentials",
    "SmsCredentials",
]
