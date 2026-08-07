"""字典数据的筛选条件，不含分页。

导出接口直接收它：导出的是筛选条件命中的全部数据，分页参数收下来也不会生效。列表接口收
`DictDataListQuery`，那个在这些字段之上加了分页。
"""

from __future__ import annotations

from pydantic import Field, model_validator

from app.core.pagination import SortQuery
from app.modules.dict.constants import DICT_LABEL_MAX_LENGTH, DICT_TYPE_MAX_LENGTH
from app.modules.dict.listing import DictDataCriteria

_SORT_FIELDS = {"dictCode", "dictSort", "dictLabel", "dictValue", "dictType", "createTime"}


class DictDataFilterQuery(SortQuery):
    """字典数据列表支持的筛选项，对应 RuoYi SysDictDataBo。

    不继承 `RuoYiBaseQuery`：RuoYi 的 `buildQueryWrapper` 没有拼时间范围，收一个不往 where 里
    放的参数，等于让前端以为筛得动。
    """

    dict_type: str | None = Field(None, alias="dictType", max_length=DICT_TYPE_MAX_LENGTH)
    dict_label: str | None = Field(None, alias="dictLabel", max_length=DICT_LABEL_MAX_LENGTH)
    dict_sort: int | None = Field(None, alias="dictSort")

    @model_validator(mode="after")
    def _validate_sort_fields(self) -> DictDataFilterQuery:
        self.check_sort_fields(_SORT_FIELDS)
        return self

    def to_criteria(self) -> DictDataCriteria:
        return DictDataCriteria(
            dict_type=self.dict_type,
            dict_label=self.dict_label,
            dict_sort=self.dict_sort,
            sort=self.to_sort(),
        )
