"""一条存储配置的对外表示。列表、详情和写入的响应都是它。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import format_datetime, serialize_long
from app.modules.oss.service import OssConfigView


class OssConfigResponse(BaseModel):
    """一条存储配置，对应 RuoYi SysOssConfigVo。

    **少一个 `secretKey`**：RuoYi 会把它原样返回，于是能打开这个列表的人就拿到了桶的写权限。
    要换密钥就整条重填，读不回来是故意的。
    """

    model_config = ConfigDict(populate_by_name=True)

    oss_config_id: int | str = Field(alias="ossConfigId")
    config_key: str = Field(alias="configKey")
    access_key: str = Field(alias="accessKey")
    bucket_name: str = Field(alias="bucketName")
    prefix: str
    endpoint: str
    domain: str
    is_https: str = Field(alias="isHttps", description="Y=是，N=否")
    region: str
    access_policy: str = Field(alias="accessPolicy", description="0私有 1公开 2自定义")
    status: str = Field(description="是否默认：0=是，1=否")
    ext1: str | None = None
    remark: str | None = None
    create_time: str | None = Field(None, alias="createTime")

    @classmethod
    def from_view(cls, view: OssConfigView) -> OssConfigResponse:
        return cls(
            oss_config_id=serialize_long(view.id),
            config_key=view.config_key,
            access_key=view.access_key,
            bucket_name=view.bucket_name,
            prefix=view.prefix,
            endpoint=view.endpoint,
            domain=view.domain,
            is_https=view.is_https,
            region=view.region,
            access_policy=view.access_policy,
            status=view.status,
            ext1=view.ext1,
            remark=view.remark,
            create_time=format_datetime(view.created_at),
        )
