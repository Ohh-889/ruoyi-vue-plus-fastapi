"""一条参数的对外表示。列表、详情和写入的响应都是它。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import format_datetime, serialize_long
from app.modules.config.service import ConfigView


class ConfigResponse(BaseModel):
    """一条参数，对应 RuoYi SysConfigVo。"""

    model_config = ConfigDict(populate_by_name=True)

    config_id: int | str = Field(alias="configId")
    config_name: str = Field(alias="configName")
    config_key: str = Field(alias="configKey")
    config_value: str = Field(alias="configValue")
    config_type: str = Field(alias="configType")
    remark: str | None = None
    create_time: str | None = Field(None, alias="createTime")

    @classmethod
    def from_view(cls, view: ConfigView) -> ConfigResponse:
        return cls(
            config_id=serialize_long(view.id),
            config_name=view.config_name,
            config_key=view.config_key,
            config_value=view.config_value,
            config_type=view.config_type,
            remark=view.remark,
            create_time=format_datetime(view.created_at),
        )
