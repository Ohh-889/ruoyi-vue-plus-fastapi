"""本模块里**不需要配置化**的常量。

能在部署时调的（开关、类型、位数、有效期）都在 `app/config.py` + `.env`，不在这里——
写死在代码里的东西，改一次就要发一次版。这里只放"改了就是改行为、不该由运维调"的：
redis 命名空间、字符集、图片尺寸。
"""

from __future__ import annotations

#: 验证码在 redis 里的命名空间。真实 key 还会带上客户端的全局前缀（见 `app/infra/redis`），
#: 单独一个命名空间，运维排查和 `delete_by_pattern("captcha:*")` 才有下手的地方。
KEY_NAMESPACE = "captcha"

#: 排除易混字符（0/O、1/I/L、2/Z），它们扭曲之后连出题的人都认不出来。少这 7 个字符换来的
#: 强度损失可以忽略（4 位仍有 29^4 ≈ 70 万种，而验证码防的是自动化重试、不是穷举），无效失败
#: 却会实实在在减少。同理只用大写：比对本来就大小写不敏感，图上再混用只会让人犹豫。
ALPHABET = "3456789ABCDEFGHJKMNPQRSTUVWXY"

#: 图片尺寸，对齐 RuoYi 的 160x60。
IMAGE_WIDTH = 160
IMAGE_HEIGHT = 60
