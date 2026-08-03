"""所有登录方式共同的形状。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from app.modules.auth.constants import GrantType


@dataclass(frozen=True, slots=True, kw_only=True)
class LoginCredentials:
    """所有登录方式共有的部分：从哪个端来、进哪个租户。

    凭据本身各方式自己声明，见同目录下的各个模块。

    `grant_type` 是类属性不是字段：一种凭据只对应一种登录方式，写成字段就能构造出
    `PasswordCredentials(grant_type=EMAIL)` 这种东西，然后在策略注册表上取到错的实现。
    """

    grant_type: ClassVar[GrantType]

    client_id: str
    tenant_id: str

    @property
    def identity(self) -> str:
        """这次登录说自己是谁，登录失败时记进登录日志。

        各方式填的东西不一样（账号名 / 邮箱 / 手机号），失败时又没有账号可查，所以由凭据
        自己回答。
        """
        raise NotImplementedError
