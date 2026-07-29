"""模块内不需要配置化的常量。

注册开关和令牌有效期在 app/config.py，这里放的是账号名密码的格式规则和 redis 命名空间。
"""

from __future__ import annotations

# 令牌在 redis 里的命名空间，真实 key 还会带上客户端的全局前缀。
KEY_NAMESPACE = "auth"

# 注册表单的账号名长度，和 RuoYi RegisterBody 一致。sys_user.username 列宽 64，比这里宽
# 得多，软删除归档要往名字后面接 `#<id>`，得留出余量。
USERNAME_MIN_LENGTH = 2
USERNAME_MAX_LENGTH = 30

# 字母开头，之后是字母、数字、下划线、连字符。两条规则长在这个模式上：
# 账号名里不能有 `#`，软删除归档靠它拼出 `原名#<id>`，放进来就有人能抢占已删账号的归档名；
# 不能是纯数字，否则加手机号登录时分不出用户输的是账号还是号码。
USERNAME_PATTERN = r"^[A-Za-z][A-Za-z0-9_-]*$"

# 密码长度，同样对齐 RuoYi。上限还要再受 bcrypt 的 72 字节限制约束（见 schemas.py），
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
# 授权类型是个短标识（password / sms / social），32 位只是防滥用，不是协议约定。
GRANT_TYPE_MAX_LENGTH = 32

# POST /auth/login 实现的是账号密码登录，只认这一种授权类型。客户端开通了 sms 也不行 ——
# 短信登录是另一套流程（发码、验码），这个接口拿到的是密码，验的也只能是密码。
# 别的登录方式接进来时，各自带上自己的类型，在这里加一个常量。
PASSWORD_GRANT_TYPE = "password"
