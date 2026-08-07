"""模块内不需要配置化的常量。"""

from __future__ import annotations

# 授权客户端的默认令牌时长。
DEFAULT_ACTIVE_TIMEOUT_SECONDS = 30 * 60
DEFAULT_TOKEN_TIMEOUT_SECONDS = 7 * 24 * 60 * 60

# grant_type 列里的分隔符：一个客户端可以开通多种登录方式，存成 `password,sms,social`。
GRANT_TYPE_SEPARATOR = ","

# 一种登录方式的命名格式。分隔符和空白必须挡在写入之前：混进去之后存下来的那一行会被
# `Client.grant_types` 切成谁也匹配不上的碎片，而且只有登录时才发现。
GRANT_TYPE_PATTERN = r"^[a-z][a-z0-9_]*$"

# 一个端最多开通多少种登录方式。服务端实现的种类是个位数，上限只是防着有人拼出一个撑爆
# grant_type 列的长列表。
MAX_GRANT_TYPES = 10

# 长度上限和建表时的列宽一致，改一个要两处一起改。
CLIENT_ID_MAX_LENGTH = 64
CLIENT_KEY_MAX_LENGTH = 32
CLIENT_SECRET_MAX_LENGTH = 255
GRANT_TYPE_MAX_LENGTH = 255
DEVICE_TYPE_MAX_LENGTH = 32

# 两个超时时间的取值范围。-1 是"永不过期"，和 sa-token 的约定一致；上界是 INT 列的上限，
# 再大 MySQL 严格模式下直接报错。
MIN_TIMEOUT_SECONDS = -1
MAX_TIMEOUT_SECONDS = 2_147_483_647

# 导出时一次从库里取多少行。整张表不同时进内存，代价是页数多一点。
EXPORT_PAGE_SIZE = 500
