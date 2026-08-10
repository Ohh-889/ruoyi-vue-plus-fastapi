"""一份对象存储连接配置：连哪个桶、用什么身份、外链长什么样。

字段和取值沿用 RuoYi 的 `OssProperties` / `sys_oss_config`，迁过来的配置数据不用转换。
它是纯值对象，不碰数据库也不碰 SDK —— 配置怎么存是 `app/modules/oss/` 的事。

frozen 有两个用处：可以被多个协程共享，以及客户端缓存直接拿它当 key（改了配置自然落到
另一个 key 上，不需要一个"配置是不是还一样"的比对函数）。

拼 URL 的那几个属性是这份配置里最容易出错的部分，因为 S3 协议有两种寻址方式：
云厂商用虚拟主机式（`bucket.endpoint/key`），MinIO 一类自建的用路径式
（`endpoint/bucket/key`）。选错的表现是上传成功但外链 404。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

# endpoint 里出现这几个片段就按云厂商处理：虚拟主机式寻址，外链是 `bucket.endpoint`。
# 名单沿用 RuoYi 的 `OssConstant.CLOUD_SERVICE`，认不出来的一律当自建服务处理（路径式），
# 因为 MinIO 只能走路径式，而云厂商两种都支持。
CLOUD_ENDPOINT_MARKERS = ("aliyun", "qcloud", "qiniu", "obs")

# region 留空时给的默认值。S3 协议要求签名里必须有一个 region，自建的 MinIO 不校验它，
# 云厂商则会用自己 endpoint 里的那个，所以填什么都行，填一个广泛支持的值最省事。
DEFAULT_REGION = "us-east-1"


class AccessPolicy(StrEnum):
    """桶的访问权限。取值是数据库里的字符，和 RuoYi `sys_oss_config.access_policy` 一致。

    只有 `PRIVATE` 会影响行为：私有桶的文件不能直接给公网 URL，列表和详情要换成有时效的
    预签名地址。另外两档都当成"直接给公网 URL"。
    """

    PRIVATE = "0"
    PUBLIC = "1"
    CUSTOM = "2"


@dataclass(frozen=True, slots=True)
class StorageConfig:
    """连接一个桶所需的全部信息。"""

    # 这份配置的名字（`minio` / `aliyun` / …）。文件表上记的就是它，删文件时靠它找回当初
    # 用的是哪套存储。
    config_key: str
    # 访问站点，**不带协议头**：`127.0.0.1:9000`、`oss-cn-beijing.aliyuncs.com`。
    endpoint: str
    access_key: str
    secret_key: str
    bucket_name: str
    # 对象 key 的公共前缀，按业务分目录用（RuoYi 初始数据里的 `image` 就是这个用法）。
    prefix: str = ""
    # 自定义域名（CDN 或 MinIO 前面的网关）。填了就用它拼外链，不再用 endpoint。
    domain: str = ""
    region: str = ""
    is_https: bool = False
    access_policy: AccessPolicy = AccessPolicy.PRIVATE

    @property
    def scheme(self) -> str:
        return "https" if self.is_https else "http"

    @property
    def is_cloud(self) -> bool:
        return any(marker in self.endpoint for marker in CLOUD_ENDPOINT_MARKERS)

    @property
    def path_style(self) -> bool:
        """是否用路径式寻址。MinIO 只支持这一种，云厂商用虚拟主机式。"""
        return not self.is_cloud

    @property
    def signing_region(self) -> str:
        return self.region or DEFAULT_REGION

    @property
    def endpoint_url(self) -> str:
        """SDK 真正去连的地址。"""
        return f"{self.scheme}://{self.endpoint}"

    @property
    def presign_endpoint_url(self) -> str:
        """签预签名 URL 时用的地址：填了自定义域名就签在域名上，签出来的链接才能直接用。

        云厂商配了自定义域名时，签出来的是 `bucket.域名/key`（虚拟主机式），和 RuoYi 一致。
        把 CNAME 直接指到桶根目录的用法要另配，本项目还没有这种部署。
        """
        if self.is_cloud:
            return f"{self.scheme}://{self.domain or self.endpoint}"
        if self.domain:
            return self._with_scheme(self.domain)
        return self.endpoint_url

    @property
    def public_base_url(self) -> str:
        """公开桶的外链前缀，后面接对象 key 就是完整地址。"""
        if self.is_cloud:
            host = self.domain or f"{self.bucket_name}.{self.endpoint}"
            return f"{self.scheme}://{host}"
        base = self._with_scheme(self.domain) if self.domain else self.endpoint_url
        return f"{base}/{self.bucket_name}"

    def public_url(self, key: str) -> str:
        """一个对象的公开地址。私有桶不能用它，见 `AccessPolicy`。"""
        return f"{self.public_base_url}/{key}"

    def _with_scheme(self, host: str) -> str:
        # 自定义域名允许连协议一起填。判断放在这里而不是入库时校验：接管一个已经存了
        # `https://cdn.example.com` 的库时，那些配置照样要能用。
        if host.startswith(("http://", "https://")):
            return host
        return f"{self.scheme}://{host}"
