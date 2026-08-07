"""字典类型列表的查询条件：筛选项加分页。"""

from __future__ import annotations

from app.core.pagination import RuoYiPageQuery
from app.modules.dict.api.v1.schemas.dict_type_filter_query import DictTypeFilterQuery


class DictTypeListQuery(DictTypeFilterQuery, RuoYiPageQuery):
    """`GET /system/dict/type/list` 的入参，对应 RuoYi SysDictTypeBo + PageQuery。"""
