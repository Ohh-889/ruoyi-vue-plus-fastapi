"""文件列表的筛选条件，不含分页。"""

from __future__ import annotations

from pydantic import Field, model_validator

from app.core.pagination import RuoYiBaseQuery, SortQuery
from app.core.serialization import to_database_time
from app.modules.oss.constants import (
    CONFIG_KEY_MAX_LENGTH,
    FILE_SUFFIX_MAX_LENGTH,
    ORIGINAL_NAME_MAX_LENGTH,
)
from app.modules.oss.listing import OssCriteria

# 能拿来排序的字段。前端传别的名字直接 422，不去猜它想排哪一列——猜错了返回的是另一种顺序，
# 而不是一个错。
_SORT_FIELDS = {"ossId", "fileName", "originalName", "fileSuffix", "service", "createTime"}


class OssFilterQuery(SortQuery, RuoYiBaseQuery):
    """文件列表支持的筛选项，对应 RuoYi SysOssBo。"""

    file_name: str | None = Field(None, alias="fileName", max_length=ORIGINAL_NAME_MAX_LENGTH)
    original_name: str | None = Field(
        None, alias="originalName", max_length=ORIGINAL_NAME_MAX_LENGTH
    )
    file_suffix: str | None = Field(None, alias="fileSuffix", max_length=FILE_SUFFIX_MAX_LENGTH)
    url: str | None = Field(None, max_length=500)
    service: str | None = Field(None, max_length=CONFIG_KEY_MAX_LENGTH)
    create_by: int | None = Field(None, alias="createBy", description="上传人的用户主键")

    @model_validator(mode="after")
    def _validate_sort_fields(self) -> OssFilterQuery:
        self.check_sort_fields(_SORT_FIELDS)
        return self

    def to_criteria(self) -> OssCriteria:
        return OssCriteria(
            file_name=self.file_name,
            original_name=self.original_name,
            file_suffix=self.file_suffix,
            url=self.url,
            service=self.service,
            create_by=self.create_by,
            created_from=to_database_time(self.range_begin),
            created_to=to_database_time(self.range_end),
            sort=self.to_sort(),
        )
