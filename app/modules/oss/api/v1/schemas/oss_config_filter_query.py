"""存储配置列表的筛选条件，不含分页。"""

from __future__ import annotations

from pydantic import Field, model_validator

from app.core.pagination import RuoYiBaseQuery, SortQuery
from app.modules.oss.constants import (
    BUCKET_NAME_MAX_LENGTH,
    CONFIG_KEY_MAX_LENGTH,
    ConfigStatus,
)
from app.modules.oss.listing import OssConfigCriteria

_SORT_FIELDS = {"ossConfigId", "configKey", "bucketName", "status", "createTime"}


class OssConfigFilterQuery(SortQuery, RuoYiBaseQuery):
    """存储配置列表支持的筛选项，对应 RuoYi SysOssConfigBo 的 QueryGroup。

    配置名是等值匹配、桶名是模糊匹配，和 RuoYi `buildQueryWrapper` 一致。
    """

    config_key: str | None = Field(None, alias="configKey", max_length=CONFIG_KEY_MAX_LENGTH)
    bucket_name: str | None = Field(None, alias="bucketName", max_length=BUCKET_NAME_MAX_LENGTH)
    status: ConfigStatus | None = None

    @model_validator(mode="after")
    def _validate_sort_fields(self) -> OssConfigFilterQuery:
        self.check_sort_fields(_SORT_FIELDS)
        return self

    def to_criteria(self) -> OssConfigCriteria:
        return OssConfigCriteria(
            config_key=self.config_key,
            bucket_name=self.bucket_name,
            status=self.status,
            sort=self.to_sort(),
        )
