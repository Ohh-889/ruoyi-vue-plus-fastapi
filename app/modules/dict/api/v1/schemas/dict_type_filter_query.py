"""字典类型的筛选条件，不含分页。

导出接口直接收它：导出的是筛选条件命中的全部数据，分页参数收下来也不会生效。列表接口收
`DictTypeListQuery`，那个在这些字段之上加了分页。
"""

from __future__ import annotations

from pydantic import Field, model_validator

from app.core.pagination import RuoYiBaseQuery, SortQuery
from app.core.serialization import to_database_time
from app.modules.dict.constants import DICT_NAME_MAX_LENGTH, DICT_TYPE_MAX_LENGTH
from app.modules.dict.listing import DictTypeCriteria

# 能拿来排序的字段。前端传别的名字直接 422，不去猜它想排哪一列——猜错了返回的是另一种顺序，
# 而不是一个错。
_SORT_FIELDS = {"dictId", "dictName", "dictType", "createTime"}


class DictTypeFilterQuery(SortQuery, RuoYiBaseQuery):
    """字典类型列表支持的筛选项，对应 RuoYi SysDictTypeBo。

    名称和类型都是模糊匹配，所以这里不校验 `dictType` 的命名格式：筛选时传半截类型名是正常
    用法，写入那两个请求体才卡格式。
    """

    dict_name: str | None = Field(None, alias="dictName", max_length=DICT_NAME_MAX_LENGTH)
    dict_type: str | None = Field(None, alias="dictType", max_length=DICT_TYPE_MAX_LENGTH)

    @model_validator(mode="after")
    def _validate_sort_fields(self) -> DictTypeFilterQuery:
        self.check_sort_fields(_SORT_FIELDS)
        return self

    def to_criteria(self) -> DictTypeCriteria:
        return DictTypeCriteria(
            dict_name=self.dict_name,
            dict_type=self.dict_type,
            created_from=to_database_time(self.range_begin),
            created_to=to_database_time(self.range_end),
            sort=self.to_sort(),
        )
