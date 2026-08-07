"""新增参数的请求体。修改参数在它基础上加一个 id，见 `config_update_request.py`。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.config.constants import (
    CONFIG_KEY_MAX_LENGTH,
    CONFIG_KEY_PATTERN,
    CONFIG_NAME_MAX_LENGTH,
    CONFIG_VALUE_MAX_LENGTH,
    REMARK_MAX_LENGTH,
    ConfigType,
)
from app.modules.config.service import ConfigDraft


class ConfigSaveRequest(BaseModel):
    """新增参数的请求体，对应 RuoYi SysConfigBo。

    `configKey` 卡了命名格式，RuoYi 那边不卡：键名会拼进缓存 key，也会被代码写死引用，混进
    空格和通配符之后排查起来没有任何线索。
    """

    model_config = ConfigDict(populate_by_name=True)

    config_name: str = Field(
        alias="configName",
        min_length=1,
        max_length=CONFIG_NAME_MAX_LENGTH,
        description="参数名称",
    )
    config_key: str = Field(
        alias="configKey",
        min_length=1,
        max_length=CONFIG_KEY_MAX_LENGTH,
        pattern=CONFIG_KEY_PATTERN,
        description="参数键名",
    )
    config_value: str = Field(
        alias="configValue",
        min_length=1,
        max_length=CONFIG_VALUE_MAX_LENGTH,
        description="参数键值",
    )
    config_type: ConfigType = Field(
        ConfigType.CUSTOM, alias="configType", description="系统内置（Y是 N否）"
    )
    remark: str | None = Field(None, max_length=REMARK_MAX_LENGTH)

    def to_draft(self) -> ConfigDraft:
        return ConfigDraft(
            config_name=self.config_name,
            config_key=self.config_key,
            config_value=self.config_value,
            config_type=self.config_type,
            remark=self.remark,
        )
