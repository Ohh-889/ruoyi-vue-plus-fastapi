"""模块内不需要配置化的常量。

能在部署时调的都在 app/config.py。
"""

from __future__ import annotations

from enum import StrEnum

# 账号名列宽。归档改名要按这个长度截断，写死两处迟早会分叉。
USERNAME_MAX_LENGTH = 64

# 管理端建号时账号名的取值范围，和 RuoYi SysUserBo 的 @Size 一致，比列宽窄。列宽留着余量是
# 给归档后缀用的（见 `User.mark_deleted`），不是给人取名用的。
USERNAME_MIN_INPUT_LENGTH = 2
USERNAME_MAX_INPUT_LENGTH = 30

NICKNAME_MAX_LENGTH = 30
EMAIL_MAX_LENGTH = 50
PHONE_MAX_LENGTH = 11
REMARK_MAX_LENGTH = 500

# 手机号列宽。号码本身只有 11 位，列留到 32 是给归档后缀腾的位置（`#` 加上 id，BIGINT 最多
# 19 位）。列宽等于 11 的话截出位置就把号码本身截没了，归档值再也认不出是谁。
PHONE_COLUMN_LENGTH = 32

# 校验用的两个格式。邮箱这条只拦明显不是地址的输入，真正的验证靠发一封信过去；手机号按
# 中国大陆 11 位手机号，和 RuoYi 前端的规则一致。
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
PHONE_PATTERN = r"^1[3-9]\d{9}$"

# 建号和重置密码时的明文长度范围，和 RuoYi 前端表单一致。上限拦的是超长输入，bcrypt 只取
# 前 72 字节，再长的部分本来也不参与校验。
PASSWORD_MIN_LENGTH = 5
PASSWORD_MAX_LENGTH = 20

# 头像认的文件后缀，小写不带点，取值照抄 RuoYi `MimeTypeUtils.IMAGE_EXTENSION`。只看名字不看
# 内容：改名成 .png 的文件照样传得上去，这一条挡的是误传，不是攻击。
AVATAR_EXTENSIONS = frozenset({"bmp", "gif", "jpg", "jpeg", "png"})

# 导出时一次取多少行。取大了这一页的实体和转换结果同时压在内存里，取小了往返次数上去。
EXPORT_PAGE_SIZE = 500

# 一个人身上一次能挂多少个角色 / 岗位。上限是防御性的：没有它，一个几万项的 IN 就能让数据库
# 卡住，而这种请求通常不是攻击，是前端把整张表的 id 都拼了上来。
MAX_BINDING_IDS = 100

# 全局超级管理员的用户 id，和 RuoYi 一致。初始化脚本要显式建出这个 id 的账号，
# 不能靠自增分配。
SUPER_ADMIN_ID = 1


class UserPerm(StrEnum):
    """本模块各接口要求的权限标识。取值逐字对齐 RuoYi `SysUserController` 上的注解。

    `EDIT` 还兼着脱敏豁免：能改别人资料的人看得到明文手机号，见 `api/v1/schemas`。

    声明在自己模块里，不建全局权限码表：一张列着所有模块所有权限的表会变成谁都不敢删的
    文件，还把各模块的发版绑死。
    """

    LIST = "system:user:list"
    QUERY = "system:user:query"
    ADD = "system:user:add"
    EDIT = "system:user:edit"
    REMOVE = "system:user:remove"
    EXPORT = "system:user:export"
    IMPORT = "system:user:import"
    RESET_PWD = "system:user:resetPwd"


class Sex(StrEnum):
    """用户性别。"""

    MALE = "0"
    FEMALE = "1"
    UNKNOWN = "2"


# 用户类型。RuoYi 用它区分系统用户和 app 用户，现在只有一种，所以是常量不是枚举。
USER_TYPE_SYSTEM = "sys_user"

# 软删除归档账号名用的分隔符。注册时必须禁掉这个字符，否则有人注册 "alice#42" 就能和被
# 删掉的 42 号 alice 撞上。
ARCHIVED_NAME_SEPARATOR = "#"
