"""参数列表的查询条件：筛选项加分页。"""

from __future__ import annotations

from app.core.pagination import RuoYiPageQuery
from app.modules.config.api.v1.schemas.config_filter_query import ConfigFilterQuery


class ConfigListQuery(ConfigFilterQuery, RuoYiPageQuery):
    """`GET /system/config/list` 的入参，对应 RuoYi SysConfigBo + PageQuery。"""
