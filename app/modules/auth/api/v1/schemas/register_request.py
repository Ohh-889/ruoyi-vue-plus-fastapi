"""`POST /auth/register` 的请求体。

字段名是蛇形，不是笔误：它没有现成的前端契约，对齐的是 RuoYi RegisterBody。登录那几个是
驼峰，两套刻意不统一，理由见包的 docstring。
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from app.core.security import MAX_PASSWORD_BYTES
from app.core.tenant import DEFAULT_TENANT_ID
from app.modules.auth.constants import (
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    USERNAME_MAX_LENGTH,
    USERNAME_MIN_LENGTH,
    USERNAME_PATTERN,
)
from app.modules.auth.registration import Registration


class RegisterRequest(BaseModel):
    """整个请求体走 `@api_encrypt`，密码不会以明文出现在网络上。"""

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

    def to_registration(self) -> Registration:
        return Registration(
            tenant_id=self.tenant_id,
            username=self.username,
            password=self.password,
            captcha_id=self.uuid,
            captcha_answer=self.code,
        )
