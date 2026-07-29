"""模块内不需要配置化的常量。

有效期和重发间隔在 app/config.py，这里放的是码长、redis 命名空间和信的内容。
"""

from __future__ import annotations

# 验证码和重发冷却在 redis 里的命名空间，真实 key 还会带上客户端的全局前缀。
# 两个分开是因为冷却要在答案被 GETDEL 取走之后继续拦重发。
KEY_NAMESPACE = "email:code"
COOLDOWN_NAMESPACE = "email:cooldown"

# 6 位纯数字。RuoYi 用 4 位，这里加两位：邮件验证码的有效期按分钟算（图形验证码是秒级的
# 一次性图），4 位在 5 分钟里被撞开的概率不可忽略。纯数字是为了手机上好输。
CODE_LENGTH = 6

MAIL_SUBJECT = "登录验证码"
