"""字典类型列表的查询条件。"""

from __future__ import annotations

from pydantic import Field, model_validator

from app.core.pagination import RuoYiBaseQuery, RuoYiPageQuery
from app.core.serialization import to_database_time
from app.modules.dict.constants import DICT_NAME_MAX_LENGTH, DICT_TYPE_MAX_LENGTH
from app.modules.dict.listing import DictTypeCriteria

# 能拿来排序的字段。前端传别的名字直接 422，不去猜它想排哪一列——猜错了返回的是另一种顺序，
# 而不是一个错。
_SORT_FIELDS = {"dictId", "dictName", "dictType", "createTime"}


class DictTypeListQuery(RuoYiPageQuery, RuoYiBaseQuery):
    """`GET /system/dict/type/list` 的筛选条件，对应 RuoYi SysDictTypeBo + PageQuery。

    名称和类型都是模糊匹配，所以这里不校验 `dictType` 的命名格式：筛选时传半截类型名是正常
    用法，写入那两个请求体才卡格式。
    """

    dict_name: str | None = Field(None, alias="dictName", max_length=DICT_NAME_MAX_LENGTH)
    dict_type: str | None = Field(None, alias="dictType", max_length=DICT_TYPE_MAX_LENGTH)

    @model_validator(mode="after")
    def _validate_sort_fields(self) -> DictTypeListQuery:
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
