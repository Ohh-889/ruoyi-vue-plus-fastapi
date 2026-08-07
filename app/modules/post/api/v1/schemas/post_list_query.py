"""岗位列表的查询条件：筛选项加分页。"""

from __future__ import annotations

from app.core.pagination import RuoYiPageQuery
from app.modules.post.api.v1.schemas.post_filter_query import PostFilterQuery


class PostListQuery(PostFilterQuery, RuoYiPageQuery):
    """`GET /system/post/list` 的入参，对应 RuoYi SysPostBo + PageQuery。"""
