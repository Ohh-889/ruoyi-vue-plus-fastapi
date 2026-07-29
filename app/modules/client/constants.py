"""模块内不需要配置化的常量。"""

from __future__ import annotations

# 授权客户端的默认令牌时长。
DEFAULT_ACTIVE_TIMEOUT_SECONDS = 30 * 60
DEFAULT_TOKEN_TIMEOUT_SECONDS = 7 * 24 * 60 * 60

# grant_type 列里的分隔符：一个客户端可以开通多种登录方式，存成 `password,sms,social`。
GRANT_TYPE_SEPARATOR = ","
