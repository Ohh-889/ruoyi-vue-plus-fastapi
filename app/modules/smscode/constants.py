"""模块内不需要配置化的常量。

有效期、重发间隔和模板号在 app/config.py，这里放的是码长和 redis 命名空间。
"""

from __future__ import annotations

# 验证码和重发冷却在 redis 里的命名空间，真实 key 还会带上客户端的全局前缀。
# 两个分开是因为冷却要在答案被用掉之后继续拦重发。
# global 开头表示不按租户隔离：发码和校验都发生在登录之前，那时还不知道租户是谁。
KEY_NAMESPACE = "global:sms:code"
COOLDOWN_NAMESPACE = "global:sms:cooldown"

# 6 位纯数字，和邮箱验证码一档。短信要手输，再长会开始输错。
CODE_LENGTH = 6

# 模板变量名。阿里云的模板写成 `您的验证码是 ${code}`，腾讯云按位置传参但通常也叫 code。
# 换服务商时如果变量名不同，改这里一处。
CODE_PARAM = "code"
