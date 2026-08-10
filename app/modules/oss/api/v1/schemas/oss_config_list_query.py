"""存储配置列表的查询条件：筛选项加分页。"""

from __future__ import annotations

from app.core.pagination import RuoYiPageQuery
from app.modules.oss.api.v1.schemas.oss_config_filter_query import OssConfigFilterQuery


class OssConfigListQuery(OssConfigFilterQuery, RuoYiPageQuery):
    """`GET /resource/oss/config/list` 的入参。"""
