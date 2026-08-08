"""模块内不需要配置化的常量。"""

from __future__ import annotations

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

# 开通时建的那个管理员账号，取值范围自己声明一份，不去 import user 模块的常量。
ADMIN_USERNAME_MIN_LENGTH = 2
ADMIN_USERNAME_MAX_LENGTH = 30
ADMIN_PASSWORD_MIN_LENGTH = 5
ADMIN_PASSWORD_MAX_LENGTH = 20

# 一次能删多少个租户。上限是防御性的：没有它，一个几万项的 IN 就能让数据库卡住，而这种请求
# 通常不是攻击，是前端把整张表的 id 都拼了上来。
MAX_DELETE_IDS = 100

# 导出时一次取多少行。取大了这一页的实体和转换结果同时压在内存里，取小了往返次数上去。
EXPORT_PAGE_SIZE = 500
