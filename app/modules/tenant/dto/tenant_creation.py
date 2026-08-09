"""新增租户的入参。"""

from __future__ import annotations

from dataclasses import dataclass

from app.modules.tenant.dto.tenant_draft import TenantDraft


@dataclass(frozen=True, slots=True)
class TenantCreation:
    """租户本身，加上开通时那个管理员账号。

    账号和密码只在这里出现，建完就落进 `sys_user`，租户表不存它们。
    """

    draft: TenantDraft
    package_id: int
    username: str
    password: str
