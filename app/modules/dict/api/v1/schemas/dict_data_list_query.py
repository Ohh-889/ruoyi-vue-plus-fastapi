"""字典数据列表的查询条件。"""

from __future__ import annotations

from pydantic import Field, model_validator

from app.core.pagination import RuoYiPageQuery
from app.modules.dict.constants import DICT_LABEL_MAX_LENGTH, DICT_TYPE_MAX_LENGTH
from app.modules.dict.listing import DictDataCriteria

_SORT_FIELDS = {"dictCode", "dictSort", "dictLabel", "dictValue", "dictType", "createTime"}


class DictDataListQuery(RuoYiPageQuery):
    """`GET /system/dict/data/list` 的筛选条件，对应 RuoYi SysDictDataBo + PageQuery。

    不继承 `RuoYiBaseQuery`：RuoYi 的 `buildQueryWrapper` 没有拼时间范围，收一个不往 where 里
    放的参数，等于让前端以为筛得动。
    """

    dict_type: str | None = Field(None, alias="dictType", max_length=DICT_TYPE_MAX_LENGTH)
    dict_label: str | None = Field(None, alias="dictLabel", max_length=DICT_LABEL_MAX_LENGTH)
    dict_sort: int | None = Field(None, alias="dictSort")

    @model_validator(mode="after")
    def _validate_sort_fields(self) -> DictDataListQuery:
        self.check_sort_fields(_SORT_FIELDS)
        return self

    def to_criteria(self) -> DictDataCriteria:
        return DictDataCriteria(
            dict_type=self.dict_type,
            dict_label=self.dict_label,
            dict_sort=self.dict_sort,
            sort=self.to_sort(),
        )
