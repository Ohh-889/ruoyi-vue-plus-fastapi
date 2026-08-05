"""模块内不需要配置化的常量。

有效期和重发间隔在 app/config.py，信的主题和正文在 mail.py，这里放的是码长和 redis 命名空间。
"""

from __future__ import annotations

# 验证码和重发冷却在 redis 里的命名空间，真实 key 还会带上客户端的全局前缀。
# 两个分开是因为冷却要在答案被用掉之后继续拦重发。
# global 开头表示不按租户隔离：发码和校验都发生在登录之前，那时还不知道租户是谁。
KEY_NAMESPACE = "global:email:code"
COOLDOWN_NAMESPACE = "global:email:cooldown"

# 6 位纯数字。RuoYi 用 4 位，这里加两位：邮件验证码的有效期按分钟算（图形验证码是秒级的
# 一次性图），4 位在 5 分钟里被撞开的概率不可忽略。纯数字是为了手机上好输。
CODE_LENGTH = 6
