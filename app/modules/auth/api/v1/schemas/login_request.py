"""`POST /auth/login` 的请求体：按 grantType 分派到对应的变体。

**这个联合就是"本服务支持哪几种登录方式"的唯一清单**，加一种方式必须回到这里加成员，
否则请求体解析不出来。同目录下多一个变体文件不等于多支持一种。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Body

from app.infra.db.tenant import DEFAULT_TENANT_ID
from app.modules.auth.api.v1.schemas.email_login_request import EmailLoginRequest
from app.modules.auth.api.v1.schemas.password_login_request import PasswordLoginRequest
from app.modules.auth.api.v1.schemas.sms_login_request import SmsLoginRequest

# 文档用的示例客户端，和 sys_client 里预置的 PC 端对得上，Swagger 里点"试一下"能直接发出去。
_EXAMPLE_CLIENT_ID = "e5cd7e4891bf95d1d19206ce24a7b32e"

# Swagger UI 对请求体的 oneOf 不给变体切换，Example Value 永远按联合的第一个成员生成
# （swagger-ui#3803）。挂一组具名示例它就会出下拉框，三种方式各点得到。Redoc、Scalar 和
# openapi-typescript 读 oneOf 本来就正常，这组示例只是补 Swagger 那一处。
_EXAMPLES = {
    "password": {
        "summary": "账号密码",
        "description": "CAPTCHA_ENABLED=false 时 uuid / code 不用传。",
        "value": {
            "grantType": "password",
            "clientId": _EXAMPLE_CLIENT_ID,
            "tenantId": DEFAULT_TENANT_ID,
            "userName": "admin",
            "password": "admin123",
            "uuid": "GET /auth/code 返回的 uuid",
            "code": "1234",
        },
    },
    "email": {
        "summary": "邮箱验证码",
        "description": "先调 POST /auth/email/code 拿验证码。",
        "value": {
            "grantType": "email",
            "clientId": _EXAMPLE_CLIENT_ID,
            "tenantId": DEFAULT_TENANT_ID,
            "email": "admin@example.com",
            "emailCode": "123456",
        },
    },
    "sms": {
        "summary": "短信验证码",
        "description": "先调 POST /auth/sms/code 拿验证码。",
        "value": {
            "grantType": "sms",
            "clientId": _EXAMPLE_CLIENT_ID,
            "tenantId": DEFAULT_TENANT_ID,
            "phone": "13800138000",
            "smsCode": "123456",
        },
    },
}

# 按 grantType 分派到对应的请求体。支持哪几种由这个联合的成员决定，没有第二处写着一份清单：
# 传别的值 pydantic 直接回 422，还会把认得的 tag 列在报错里。这是 RuoYi
# `SpringUtils.containsBean(grantType + "AuthStrategy")` 那句话的等价物，只不过发生在进
# 用例之前，而且 OpenAPI 里能看到每种方式各要哪些字段。
LoginRequest = Annotated[
    PasswordLoginRequest | EmailLoginRequest | SmsLoginRequest,
    Body(discriminator="grant_type", openapi_examples=_EXAMPLES),
]
