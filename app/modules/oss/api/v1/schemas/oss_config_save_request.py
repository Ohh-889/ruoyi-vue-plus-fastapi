"""新增存储配置的请求体。修改在它基础上加一个 id，见 `oss_config_update_request.py`。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.infra.oss import AccessPolicy
from app.modules.oss.constants import (
    ACCESS_KEY_MAX_LENGTH,
    BUCKET_NAME_MAX_LENGTH,
    CONFIG_KEY_MAX_LENGTH,
    DOMAIN_MAX_LENGTH,
    ENDPOINT_MAX_LENGTH,
    EXT1_MAX_LENGTH,
    PREFIX_MAX_LENGTH,
    REGION_MAX_LENGTH,
    REMARK_MAX_LENGTH,
    SECRET_KEY_MAX_LENGTH,
    ConfigStatus,
    HttpsFlag,
)
from app.modules.oss.service import OssConfigDraft

# 配置名的格式：字母开头，往后是字母、数字、下划线和连字符。
#
# 它会拼进 redis 的缓存 key，也会被写进 `sys_oss.service` 跟着每个文件走。放开 `*` 和 `?`
# 会让按模式清缓存那条路径误伤别的 key。只卡写入，按名字查询不卡：接管一个已经装了怪名字的
# 库时，那些配置仍然用得了。
CONFIG_KEY_PATTERN = r"^[A-Za-z][A-Za-z0-9_-]*$"

_URL_SCHEMES = ("http://", "https://")


class OssConfigSaveRequest(BaseModel):
    """新增存储配置的请求体，对应 RuoYi SysOssConfigBo。

    `secretKey` 只进不出：响应里没有它，见 `OssConfigResponse`。
    """

    model_config = ConfigDict(populate_by_name=True)

    config_key: str = Field(
        alias="configKey",
        min_length=2,
        max_length=CONFIG_KEY_MAX_LENGTH,
        pattern=CONFIG_KEY_PATTERN,
        description="配置名，文件记录里存的就是它",
    )
    access_key: str = Field(alias="accessKey", min_length=2, max_length=ACCESS_KEY_MAX_LENGTH)
    secret_key: str = Field(alias="secretKey", min_length=2, max_length=SECRET_KEY_MAX_LENGTH)
    bucket_name: str = Field(alias="bucketName", min_length=2, max_length=BUCKET_NAME_MAX_LENGTH)
    endpoint: str = Field(
        min_length=2,
        max_length=ENDPOINT_MAX_LENGTH,
        description="访问站点，不要带 http:// 或 https://",
    )
    access_policy: AccessPolicy = Field(
        alias="accessPolicy", description="桶权限：0私有 1公开 2自定义"
    )
    prefix: str = Field("", max_length=PREFIX_MAX_LENGTH)
    domain: str = Field("", max_length=DOMAIN_MAX_LENGTH)
    is_https: HttpsFlag = Field(HttpsFlag.NO, alias="isHttps")
    region: str = Field("", max_length=REGION_MAX_LENGTH)
    status: ConfigStatus = Field(ConfigStatus.SPARE, description="是否默认：0=是，1=否")
    ext1: str | None = Field(None, max_length=EXT1_MAX_LENGTH)
    remark: str | None = Field(None, max_length=REMARK_MAX_LENGTH)

    @field_validator("endpoint")
    @classmethod
    def _reject_scheme(cls, value: str) -> str:
        # 协议由 isHttps 决定。带上协议头会把访问地址拼成 `http://https://…`，而那要等第一次
        # 上传才炸，报的还是"连不上"。
        if value.startswith(_URL_SCHEMES):
            raise ValueError("访问站点不要带 http:// 或 https://")
        return value

    def to_draft(self) -> OssConfigDraft:
        return OssConfigDraft(
            config_key=self.config_key,
            access_key=self.access_key,
            secret_key=self.secret_key,
            bucket_name=self.bucket_name,
            endpoint=self.endpoint,
            access_policy=self.access_policy,
            prefix=self.prefix,
            domain=self.domain,
            is_https=self.is_https,
            region=self.region,
            status=self.status,
            ext1=self.ext1,
            remark=self.remark,
        )
