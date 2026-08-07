"""字典数据列表的查询条件：筛选项加分页。"""

from __future__ import annotations

from app.core.pagination import RuoYiPageQuery
from app.modules.dict.api.v1.schemas.dict_data_filter_query import DictDataFilterQuery


class DictDataListQuery(DictDataFilterQuery, RuoYiPageQuery):
    """`GET /system/dict/data/list` 的入参，对应 RuoYi SysDictDataBo + PageQuery。"""
