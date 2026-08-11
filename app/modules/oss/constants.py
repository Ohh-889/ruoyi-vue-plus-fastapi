"""oss 模块使用的固定取值和长度上限。"""

from __future__ import annotations

from datetime import timedelta
from enum import StrEnum


class OssPerm(StrEnum):
    """文件接口要求的权限标识。取值逐字对齐 RuoYi `SysOssController` 上的注解。

    声明在自己模块里，不建全局权限码表：一张列着所有模块所有权限的表会变成谁都不敢删的
    文件，还把各模块的发版绑死。
    """

    LIST = "system:oss:list"
    QUERY = "system:oss:query"
    UPLOAD = "system:oss:upload"
    DOWNLOAD = "system:oss:download"
    REMOVE = "system:oss:remove"


class OssConfigPerm(StrEnum):
    """存储配置接口要求的权限标识，对齐 RuoYi `SysOssConfigController`。

    这几个码管的是 AccessKey 和 SecretKey，别跟着文件那几个一起发给普通角色。
    """

    LIST = "system:ossConfig:list"
    ADD = "system:ossConfig:add"
    EDIT = "system:ossConfig:edit"
    REMOVE = "system:ossConfig:remove"


class HttpsFlag(StrEnum):
    """`sys_oss_config.is_https` 的取值，和 RuoYi 一致（不是 0/1）。"""

    YES = "Y"
    NO = "N"


class ConfigStatus(StrEnum):
    """是否默认配置。取值反直觉，是 RuoYi 的口径：**0 才是"是"**。

    一个租户下最多一条 `DEFAULT`，切换默认配置时先把全部置成 `SPARE` 再置一条。
    """

    DEFAULT = "0"
    SPARE = "1"


# RuoYi 初始数据里的四条内置配置（minio / qiniu / aliyun / qcloud），删不掉。
#
# 删掉之后，`sys_oss.service` 里记着这个名字的历史文件就再也找不到该连哪个桶 —— 既下载不了
# 也删不掉。改配置内容照常允许。
SYSTEM_CONFIG_IDS = frozenset({1, 2, 3, 4})

# 私有桶的临时访问地址有效期。和 RuoYi 的 120 秒一致。
#
# 这个值只够"页面加载完就点开"，不够转发给别人，正是私有桶想要的效果。调长会让链接在有效期
# 内脱离权限体系 —— 拿到链接的人不需要登录。
PRESIGNED_URL_TTL = timedelta(seconds=120)

# 直传凭证的有效期。
#
# 管的是**发起**上传的期限，不是传完的期限：桶收下请求之后传多久都行，所以这个值不用跟着
# 文件大小放大。给到 30 分钟是留给"选完文件去接了杯水再点上传"这种真实操作节奏。
DIRECT_UPLOAD_TTL = timedelta(minutes=30)

# 直传的待确认记录在 redis 里存多久。
#
# 比凭证长一截：凭证刚好过期时用户可能正在传最后几个字节，confirm 还没发出来。这条记录没了
# 的后果是文件已经在桶里但登记不进库，只能重传。
PENDING_UPLOAD_TTL = DIRECT_UPLOAD_TTL + timedelta(minutes=30)

# 存储配置在 redis 里的命名空间，真实 key 还会带上客户端的全局前缀。
#
# 不用 global 开头：各租户可以配各自的桶，共用一个 key 会让 A 租户的文件传进 B 租户的桶。
CACHE_NAMESPACE = "oss:config"

# "哪条是默认配置"单独缓存一个 key，对应 RuoYi 的 `OssConstant.DEFAULT_CONFIG_KEY`。
# 每次上传都要读它，而按 status 查库要扫全表。
DEFAULT_CONFIG_CACHE_KEY = f"{CACHE_NAMESPACE}:default"

# 直传待确认记录的命名空间。
#
# 同样不用 global 开头：签发凭证时已经登录，租户是确定的。跟着租户走能顺带挡住"拿 A 租户的
# 凭证去 B 租户确认"—— 确认那一步在另一个租户的上下文里根本读不到这条记录。
PENDING_UPLOAD_NAMESPACE = "oss:pending"

# 缓存的兜底过期时间。写入路径每次都会主动失效，这个 TTL 只在失效漏掉时兜底（比如进程在
# 提交之后、失效之前被杀）。
CACHE_TTL = timedelta(hours=12)

# 长度上限和建表时的列宽一致，改一个要两处一起改。
CONFIG_KEY_MAX_LENGTH = 20
ACCESS_KEY_MAX_LENGTH = 255
SECRET_KEY_MAX_LENGTH = 255
BUCKET_NAME_MAX_LENGTH = 255
PREFIX_MAX_LENGTH = 255
ENDPOINT_MAX_LENGTH = 255
DOMAIN_MAX_LENGTH = 255
REGION_MAX_LENGTH = 255
EXT1_MAX_LENGTH = 255
REMARK_MAX_LENGTH = 500
ORIGINAL_NAME_MAX_LENGTH = 255
FILE_SUFFIX_MAX_LENGTH = 10
