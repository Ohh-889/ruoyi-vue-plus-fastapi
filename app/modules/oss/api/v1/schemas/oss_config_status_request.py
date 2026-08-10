"""切换默认配置的请求体。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.oss.constants import ConfigStatus


class OssConfigStatusRequest(BaseModel):
    """`PUT /resource/oss/config/changeStatus` 的入参。

    只认这两个字段。RuoYi 那条收的是整个 Bo 且不校验，于是一次"设为默认"的调用能顺带把
    endpoint 和密钥改掉 —— 而这个接口在前端是列表页上的一个开关。
    """

    model_config = ConfigDict(populate_by_name=True)

    oss_config_id: int = Field(alias="ossConfigId", gt=0, description="配置主键")
    status: ConfigStatus = Field(description="是否默认：0=是，1=否")
