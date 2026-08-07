"""客户端列表的查询条件：筛选项加分页。"""

from __future__ import annotations

from app.core.pagination import RuoYiPageQuery
from app.modules.client.api.v1.schemas.client_filter_query import ClientFilterQuery


class ClientListQuery(ClientFilterQuery, RuoYiPageQuery):
    """`GET /system/client/list` 的入参，对应 RuoYi SysClientBo + PageQuery。"""
