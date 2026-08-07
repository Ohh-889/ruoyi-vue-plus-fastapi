"""参数列表的筛选条件，不含分页。

导出接口直接收它：导出的是筛选条件命中的全部数据，分页参数收下来也不会生效。列表接口收
`ConfigListQuery`，那个在这些字段之上加了分页。
"""

from __future__ import annotations

from pydantic import Field, model_validator

from app.core.pagination import RuoYiBaseQuery, SortQuery
from app.core.serialization import to_database_time
from app.modules.config.constants import (
    CONFIG_KEY_MAX_LENGTH,
    CONFIG_NAME_MAX_LENGTH,
    ConfigType,
)
from app.modules.config.listing import ConfigCriteria

# 能拿来排序的字段。前端传别的名字直接 422，不去猜它想排哪一列——猜错了返回的是另一种顺序，
# 而不是一个错。
_SORT_FIELDS = {"configId", "configName", "configKey", "configType", "createTime"}


class ConfigFilterQuery(SortQuery, RuoYiBaseQuery):
    """参数列表支持的筛选项，对应 RuoYi SysConfigBo。

    名称和键名都是模糊匹配，所以这里不校验 `configKey` 的命名格式：筛选时传半截键名是正常
    用法，写入那两个请求体才卡格式。
    """

    config_name: str | None = Field(None, alias="configName", max_length=CONFIG_NAME_MAX_LENGTH)
    config_key: str | None = Field(None, alias="configKey", max_length=CONFIG_KEY_MAX_LENGTH)
    config_type: ConfigType | None = Field(None, alias="configType")

    @model_validator(mode="after")
    def _validate_sort_fields(self) -> ConfigFilterQuery:
        self.check_sort_fields(_SORT_FIELDS)
        return self

    def to_criteria(self) -> ConfigCriteria:
        return ConfigCriteria(
            config_name=self.config_name,
            config_key=self.config_key,
            config_type=self.config_type,
            created_from=to_database_time(self.range_begin),
            created_to=to_database_time(self.range_end),
            sort=self.to_sort(),
        )
