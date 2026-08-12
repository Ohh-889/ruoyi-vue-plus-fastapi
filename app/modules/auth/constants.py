"""模块内不需要配置化的常量。

注册开关和令牌有效期在 app/config.py，这里放的是账号名密码的格式规则和 redis 命名空间。
"""

from __future__ import annotations

from enum import StrEnum


class OnlinePerm(StrEnum):
    """在线会话那几条管理端接口要求的权限标识。取值逐字对齐 RuoYi
    `SysUserOnlineController` 上的注解，以及它菜单数据里的 `monitor:online:batchLogout`。

    码是 `monitor:*`：RuoYi 把在线会话放在系统监控菜单下，而这里的端点跟着会话落在 auth
    模块。码不跟着端点走——它同时写在 `sys_menu.perms` 和前端按钮上，改一个字三处要一起改。
    """

    LIST = "monitor:online:list"
    FORCE_LOGOUT = "monitor:online:forceLogout"
    BATCH_LOGOUT = "monitor:online:batchLogout"


class GrantType(StrEnum):
    """本服务实现了哪几种登录方式。

    取值要和 `sys_client.grant_type` 里存的字符串对上：客户端那一列决定"这个端开通了什么"，
    这个枚举决定"服务端做了什么"，两者都满足才登得进来。

    加一种登录方式要改的地方列在 README，缺一处就跑不起来。漏掉凭据、策略、注册表这三处
    的任何一处，tests/modules/auth/test_strategies.py 会红。
    """

    PASSWORD = "password"
    EMAIL = "email"
    SMS = "sms"


# 令牌在 redis 里的命名空间，真实 key 还会带上客户端的全局前缀。
# global 开头表示不按租户隔离：这些 key 在登录之前就要写（那时还不知道租户是谁），而强退、
# 在线列表这些管理接口是带着租户上下文来读它们的，跟着租户走就会读不到。
KEY_NAMESPACE = "global:auth"
# 登录失败计数的命名空间，和令牌分开：一个按摘要存、一个按身份存，混在一起扫不出来。
# 租户已经拼在 key 里（见 lockout.py），不需要再按租户隔离一次。
LOCKOUT_KEY_NAMESPACE = "global:auth:login-fail"

# 注册表单的账号名长度，和 RuoYi RegisterBody 一致。sys_user.username 列宽 64，比这里宽
# 得多，软删除归档要往名字后面接 `#<id>`，得留出余量。
USERNAME_MIN_LENGTH = 2
USERNAME_MAX_LENGTH = 30

# 字母开头，之后是字母、数字、下划线、连字符。两条规则长在这个模式上：
# 账号名里不能有 `#`，软删除归档靠它拼出 `原名#<id>`，放进来就有人能抢占已删账号的归档名；
# 不能是纯数字，否则加手机号登录时分不出用户输的是账号还是号码。
USERNAME_PATTERN = r"^[A-Za-z][A-Za-z0-9_-]*$"

# 密码长度，同样对齐 RuoYi。上限还要再受 bcrypt 的 72 字节限制约束（见
# schemas/register_request.py 的 password_fits_bcrypt），
# 30 个汉字换算成 utf-8 是 90 字节，光靠字符数拦不住。
PASSWORD_MIN_LENGTH = 5
PASSWORD_MAX_LENGTH = 30

# 登录表单只做防滥用的长度上限，不套上面那套注册规则。存量账号（从 RuoYi 导过来的、管理员
# 直接建的、规则改之前注册的）不一定符合现在的格式，套上去就是让这批人登不进来。
# 64 是 sys_user.username 的列宽，比它长的账号名库里不可能存在。
LOGIN_USERNAME_MAX_LENGTH = 64
# 密码同理，比注册上限放宽。超过 72 字节的密码 verify_password 一律判 False，不会报错。
LOGIN_PASSWORD_MAX_LENGTH = 128
# 64 是 sys_client.client_id 的列宽，比它长的客户端库里不可能存在。
CLIENT_ID_MAX_LENGTH = 64

# 50 是 sys_user.email 的列宽。这个模式只挡明显的手误（缺 @、带空格、没有域名后缀），
# 真正判定地址存不存在的是那封信发不发得出去。要更严的话得引入 email-validator。
EMAIL_MAX_LENGTH = 50
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
# 邮箱验证码的长度上限，只是防滥用，真实长度由 emailcode 模块决定。
EMAIL_CODE_MAX_LENGTH = 16

# sys_user.phonenumber 的列宽就是 11，只收国内号码。号码位数不对拦在这里，是不是真号
# 由那条短信发不发得出去决定。
PHONE_LENGTH = 11
PHONE_PATTERN = r"^1[3-9]\d{9}$"
# 手机验证码的长度上限，只是防滥用，真实长度由 smscode 模块决定。
SMS_CODE_MAX_LENGTH = 16
