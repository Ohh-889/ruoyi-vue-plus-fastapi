"""修改参数的请求体。"""

from __future__ import annotations

from pydantic import Field

from app.modules.config.api.v1.schemas.config_save_request import ConfigSaveRequest


class ConfigUpdateRequest(ConfigSaveRequest):
    """新增那份加一个 id。继承是为了让两个请求体的字段一起变，分开写会漏。"""

    config_id: int = Field(alias="configId", gt=0, description="参数主键")
