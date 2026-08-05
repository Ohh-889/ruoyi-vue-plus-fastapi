"""模块内不需要配置化的常量。

能在部署时调的（开关、类型、位数、有效期）都在 app/config.py。
"""

from __future__ import annotations

# 验证码在 redis 里的命名空间，真实 key 还会带上客户端的全局前缀。
# global 开头表示不按租户隔离：出图和校验都发生在登录之前，那时还不知道租户是谁。
KEY_NAMESPACE = "global:captcha"

# 去掉易混字符 0/O、1/I/L、2/Z。4 位还有 29^4 ≈ 70 万种组合，够挡自动化重试。
# 只用大写，比对本来就不区分大小写。
ALPHABET = "3456789ABCDEFGHJKMNPQRSTUVWXY"

IMAGE_WIDTH = 160
IMAGE_HEIGHT = 60
