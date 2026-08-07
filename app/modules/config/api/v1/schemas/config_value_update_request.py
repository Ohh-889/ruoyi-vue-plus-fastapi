"""按键名改参数值的请求体。

只有键名和键值两个字段，不继承 `ConfigSaveRequest`。RuoYi 的 `updateByKey` 收整个 Bo 而且
没标 `@Validated`，于是一次"把某个开关打开"的调用能顺带把参数名称和备注清空，而调用方多半
只想改一个值。要改名称、是否内置这些，走 `PUT /system/config`。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.config.constants import CONFIG_KEY_MAX_LENGTH, CONFIG_VALUE_MAX_LENGTH


class ConfigValueUpdateRequest(BaseModel):
    """`PUT /system/config/updateByKey` 的请求体。"""

    model_config = ConfigDict(populate_by_name=True)

    config_key: str = Field(
        alias="configKey",
        min_length=1,
        max_length=CONFIG_KEY_MAX_LENGTH,
        description="参数键名",
    )
    config_value: str = Field(
        alias="configValue",
        min_length=1,
        max_length=CONFIG_VALUE_MAX_LENGTH,
        description="参数键值",
    )
