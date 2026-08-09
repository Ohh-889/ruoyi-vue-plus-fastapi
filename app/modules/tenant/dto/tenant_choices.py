"""登录页要的租户下拉框内容。"""

from __future__ import annotations

from dataclasses import dataclass

from app.modules.tenant.dto.tenant_option import TenantOption


@dataclass(frozen=True, slots=True)
class TenantChoices:
    """还没登录的人也拿得到的那份。

    `enabled` 为 False 时 `options` 一定是空的，前端据此不显示下拉框，登录请求走默认租户。
    """

    enabled: bool
    options: list[TenantOption]
