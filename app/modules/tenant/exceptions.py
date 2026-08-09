"""租户模块的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。
"""

from __future__ import annotations

from collections.abc import Sequence
from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class TenantError(Exception):
    """租户模块的业务异常基类。"""


class TenantNotFound(TenantError):
    """租户编号在库里没有对应的行。"""

    def __init__(self, tenant_id: str) -> None:
        super().__init__(f"租户不存在：{tenant_id}")
        self.tenant_id = tenant_id


class TenantRecordNotFound(TenantError):
    """按主键取租户时没有对应的行，或者那一行已经被软删除。

    和 `TenantNotFound` 分开是因为定位方式不同：这个按管理页的主键找，那个按别的表用来标记
    归属的租户编号找。两者的对外状态码也不一样。
    """

    def __init__(self, record_id: int) -> None:
        super().__init__(f"租户不存在：{record_id}")
        self.record_id = record_id


class TenantPackageNotFound(TenantError):
    """套餐 id 在库里没有对应的行，或者那一行已经被软删除。"""

    def __init__(self, package_id: int) -> None:
        super().__init__(f"租户套餐不存在：{package_id}")
        self.package_id = package_id


class TenantPackageNameTaken(TenantError):
    """套餐名称已经被别的套餐占了。"""

    def __init__(self, package_name: str) -> None:
        super().__init__(f"套餐名称已存在：{package_name}")
        self.package_name = package_name


class TenantPackageInUse(TenantError):
    """想删的套餐还挂着租户。

    `sys_tenant.package_id` 没有外键，删掉之后那几家租户指向一行不存在的数据，直到下次同步
    套餐才会以 404 的形式冒出来。
    """

    def __init__(self, package_ids: Sequence[int]) -> None:
        super().__init__(f"租户套餐已被使用：{','.join(str(one) for one in package_ids)}")
        self.package_ids = list(package_ids)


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


class CompanyNameTaken(TenantError):
    """企业名称已经被别的租户占了。"""

    def __init__(self, company_name: str) -> None:
        super().__init__(f"企业名称已存在：{company_name}")
        self.company_name = company_name


class ManagementTenantProtected(TenantError):
    """想改或者想删管理租户。

    管理租户是超管所在的那一家，它的数据里躺着全平台的菜单和初始字典。停用它等于让所有人
    登不进后台，删掉它连"再建一个租户"这件事都做不了。
    """

    def __init__(self, subject: str) -> None:
        super().__init__(f"不允许操作管理租户：{subject}")
        self.subject = subject


class TenantIdExhausted(TenantError):
    """连着几次都随机到已经用过的租户编号。"""

    def __init__(self, attempts: int) -> None:
        super().__init__(f"连续 {attempts} 次都没能生成未被占用的租户编号")
        self.attempts = attempts


# 由 app/main.py 在启动时登记进全局映射表。
#
# 停用和过期都用 403：凭据是对的，是这个租户不让用，重新登录也没有意义。两者分开是因为
# 过期的处理方式是续费，前端可能要引导到不同的地方，文案得说清楚是哪种。
TENANT_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 400 而不是 404：路径上没有这个租户，是请求里带的编号不对。404 会让前端以为接口不存在。
    TenantNotFound: ErrorMapping(HTTPStatus.BAD_REQUEST, "租户不存在"),
    # 404：主键在路径上，指向的东西不存在。
    TenantRecordNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "租户不存在"),
    TenantPackageNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "租户套餐不存在"),
    TenantPackageNameTaken: ErrorMapping(HTTPStatus.CONFLICT, "套餐名称已存在"),
    # 409：请求本身没毛病，是和库里已有的租户冲突。
    TenantPackageInUse: ErrorMapping(HTTPStatus.CONFLICT, "租户套餐已被使用"),
    TenantDisabled: ErrorMapping(HTTPStatus.FORBIDDEN, "租户已停用，请联系管理员"),
    TenantExpired: ErrorMapping(HTTPStatus.FORBIDDEN, "租户已过期，请联系管理员续期"),
    # 409：请求本身没毛病，是和当前租户已有的用户数冲突。
    TenantAccountLimitReached: ErrorMapping(HTTPStatus.CONFLICT, "租户的用户数已达上限"),
    CompanyNameTaken: ErrorMapping(HTTPStatus.CONFLICT, "企业名称已存在"),
    ManagementTenantProtected: ErrorMapping(HTTPStatus.FORBIDDEN, "不允许操作管理租户"),
    # 500：一百万个取值全被占满是运维问题，不是这次请求填错了什么。
    TenantIdExhausted: ErrorMapping(
        HTTPStatus.INTERNAL_SERVER_ERROR, "租户编号已用尽，请联系管理员"
    ),
}
