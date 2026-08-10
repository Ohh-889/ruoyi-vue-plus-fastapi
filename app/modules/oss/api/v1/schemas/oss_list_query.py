"""文件列表的查询条件：筛选项加分页。"""

from __future__ import annotations

from app.core.pagination import RuoYiPageQuery
from app.modules.oss.api.v1.schemas.oss_filter_query import OssFilterQuery


class OssListQuery(OssFilterQuery, RuoYiPageQuery):
    """`GET /resource/oss/list` 的入参，对应 RuoYi SysOssBo + PageQuery。"""
