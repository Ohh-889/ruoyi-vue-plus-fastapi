"""`POST /auth/login` 的请求体：按 grantType 分派到对应的变体。

**这个联合就是"本服务支持哪几种登录方式"的唯一清单**，加一种方式必须回到这里加成员，
否则请求体解析不出来。同目录下多一个变体文件不等于多支持一种。
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

from app.modules.auth.api.v1.schemas.email_login_request import EmailLoginRequest
from app.modules.auth.api.v1.schemas.password_login_request import PasswordLoginRequest
from app.modules.auth.api.v1.schemas.sms_login_request import SmsLoginRequest

# 按 grantType 分派到对应的请求体。支持哪几种由这个联合的成员决定，没有第二处写着一份清单：
# 传别的值 pydantic 直接回 422，还会把认得的 tag 列在报错里。这是 RuoYi
# `SpringUtils.containsBean(grantType + "AuthStrategy")` 那句话的等价物，只不过发生在进
# 用例之前，而且 OpenAPI 里能看到每种方式各要哪些字段。
LoginRequest = Annotated[
    PasswordLoginRequest | EmailLoginRequest | SmsLoginRequest,
    Field(discriminator="grant_type"),
]
