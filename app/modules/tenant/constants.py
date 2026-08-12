"""模块内不需要配置化的常量。"""

from __future__ import annotations

from enum import StrEnum


class TenantPerm(StrEnum):
    """租户那几条接口要求的权限标识。取值逐字对齐 RuoYi `SysTenantController` 上的注解。

    动态租户切换和两条同步（字典、参数）没有对应的码：RuoYi 在那三条上只挂了
    `@SaCheckRole(SUPER_ADMIN)`，超管身份本身就是门禁。

    声明在自己模块里，不建全局权限码表：一张列着所有模块所有权限的表会变成谁都不敢删的
    文件，还把各模块的发版绑死。
    """

    LIST = "system:tenant:list"
    QUERY = "system:tenant:query"
    ADD = "system:tenant:add"
    EDIT = "system:tenant:edit"
    REMOVE = "system:tenant:remove"
    EXPORT = "system:tenant:export"


class TenantPackagePerm(StrEnum):
    """套餐那几条接口要求的权限标识。取值逐字对齐 RuoYi `SysTenantPackageController` 上的注解。

    声明在自己模块里，不建全局权限码表：一张列着所有模块所有权限的表会变成谁都不敢删的
    文件，还把各模块的发版绑死。

    端点引常量不写字面量。同一个码同时存在于这里、`sys_menu.perms` 和前端三处，写字面量
    意味着改一处另外两处静默失配，症状是按钮永远点不动而没有任何报错。
    """

    LIST = "system:tenantPackage:list"
    QUERY = "system:tenantPackage:query"
    ADD = "system:tenantPackage:add"
    EDIT = "system:tenantPackage:edit"
    REMOVE = "system:tenantPackage:remove"
    EXPORT = "system:tenantPackage:export"


# 用户数量不限。RuoYi 用 -1 表示，不是 NULL，判断上限时要先挡掉这个值。
UNLIMITED_ACCOUNTS = -1

# menu_ids 列里的分隔符。
MENU_ID_SEPARATOR = ","

# 租户编号的位数。生成的是纯数字串，前导零有意义，所以那一列是 varchar 不是整型。
TENANT_ID_LENGTH = 6

# 生成租户编号时最多重试几次。六位数有一百万个取值，连着撞上说明这个部署的租户数已经和取值
# 空间同量级，再随机下去只会更慢，不如直接抛错让人来扩位数。
TENANT_ID_MAX_ATTEMPTS = 10

# 管理租户那一行的主键。初始化脚本建的就是它，删掉之后超管进不了后台，也没人能再建租户。
MANAGEMENT_TENANT_PK = 1

# 和建表时的列宽一致，改动要连迁移一起改。
CONTACT_USER_NAME_MAX_LENGTH = 20
CONTACT_PHONE_MAX_LENGTH = 20
COMPANY_NAME_MAX_LENGTH = 30
LICENSE_NUMBER_MAX_LENGTH = 30
ADDRESS_MAX_LENGTH = 200
INTRO_MAX_LENGTH = 200
DOMAIN_MAX_LENGTH = 200
REMARK_MAX_LENGTH = 200

# 套餐表的列宽，同样和建表时一致。备注单独一个常量而不是复用租户那个：两张表的备注恰好都是
# 200，共用一个常量会让改其中一张表的列宽静默改掉另一张表的校验。
PACKAGE_NAME_MAX_LENGTH = 20
PACKAGE_MENU_IDS_MAX_LENGTH = 3000
PACKAGE_REMARK_MAX_LENGTH = 200

# 一个套餐最多能勾多少个菜单。真正的上限是 menu_ids 那一列的 3000 字符，这条只是先挡住明显
# 离谱的入参，精确的长度校验在请求体上按拼接后的串算。
MAX_PACKAGE_MENU_IDS = 500

# 开通时建的那个管理员账号，取值范围自己声明一份，不去 import user 模块的常量。
ADMIN_USERNAME_MIN_LENGTH = 2
ADMIN_USERNAME_MAX_LENGTH = 30
ADMIN_PASSWORD_MIN_LENGTH = 5
ADMIN_PASSWORD_MAX_LENGTH = 20

# 一次能删多少个租户、多少个套餐。上限是防御性的：没有它，一个几万项的 IN 就能让数据库卡住，
# 而这种请求通常不是攻击，是前端把整张表的 id 都拼了上来。
MAX_DELETE_IDS = 100

# 导出时一次取多少行。取大了这一页的实体和转换结果同时压在内存里，取小了往返次数上去。
EXPORT_PAGE_SIZE = 500
