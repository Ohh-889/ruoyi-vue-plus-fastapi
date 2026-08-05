"""租户模块的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class TenantError(Exception):
    """租户模块的业务异常基类。"""


class TenantNotFound(TenantError):
    """租户编号在库里没有对应的行。"""

    def __init__(self, tenant_id: str) -> None:
        super().__init__(f"租户不存在：{tenant_id}")
        self.tenant_id = tenant_id


class TenantPackageNotFound(TenantError):
    """套餐 id 在库里没有对应的行，或者那一行已经被软删除。"""

    def __init__(self, package_id: int) -> None:
        super().__init__(f"租户套餐不存在：{package_id}")
        self.package_id = package_id


class TenantDisabled(TenantError):
    """租户被停用，整个租户的人都不能登录。"""

    def __init__(self, tenant_id: str) -> None:
        super().__init__(f"租户已停用：{tenant_id}")
        self.tenant_id = tenant_id


class TenantExpired(TenantError):
    """租户已过期。"""

    def __init__(self, tenant_id: str) -> None:
        super().__init__(f"租户已过期：{tenant_id}")
        self.tenant_id = tenant_id


class TenantAccountLimitReached(TenantError):
    """租户的用户数到上限了。"""

    def __init__(self, tenant_id: str, limit: int) -> None:
        super().__init__(f"租户 {tenant_id} 的用户数已达上限 {limit}")
        self.tenant_id = tenant_id
        self.limit = limit


# 由 app/main.py 在启动时登记进全局映射表。
#
# 停用和过期都用 403：凭据是对的，是这个租户不让用，重新登录也没有意义。两者分开是因为
# 过期的处理方式是续费，前端可能要引导到不同的地方，文案得说清楚是哪种。
TENANT_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 400 而不是 404：路径上没有这个租户，是请求里带的编号不对。404 会让前端以为接口不存在。
    TenantNotFound: ErrorMapping(HTTPStatus.BAD_REQUEST, "租户不存在"),
    # 404：套餐 id 在路径上，指向的东西不存在。
    TenantPackageNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "租户套餐不存在"),
    TenantDisabled: ErrorMapping(HTTPStatus.FORBIDDEN, "租户已停用，请联系管理员"),
    TenantExpired: ErrorMapping(HTTPStatus.FORBIDDEN, "租户已过期，请联系管理员续期"),
    # 409：请求本身没毛病，是和当前租户已有的用户数冲突。
    TenantAccountLimitReached: ErrorMapping(HTTPStatus.CONFLICT, "租户的用户数已达上限"),
}
