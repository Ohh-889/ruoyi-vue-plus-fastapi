"""客户端的筛选条件，不含分页。

导出接口直接收它：导出的是筛选条件命中的全部数据，分页参数收下来也不会生效。列表接口收
`ClientListQuery`，那个在这些字段之上加了分页。
"""

from __future__ import annotations

from pydantic import Field, model_validator

from app.core.pagination import SortQuery
from app.modules.client.constants import CLIENT_ID_MAX_LENGTH, CLIENT_KEY_MAX_LENGTH
from app.modules.client.listing import ClientCriteria
from app.shared.enums import Status

# 能拿来排序的字段。前端传别的名字直接 422，不去猜它想排哪一列——猜错了返回的是另一种顺序，
# 而不是一个错。
_SORT_FIELDS = {"id", "clientId", "clientKey", "status"}


class ClientFilterQuery(SortQuery):
    """客户端列表支持的筛选项，对应 RuoYi SysClientBo。

    SysClientBo 上 `clientKey` / `clientSecret` 标着不能为空，那是写入时的校验；查询时它们
    都是可选的筛选项。

    不带 `beginTime` / `endTime`：这张表的查询条件里没有时间区间，`SysClientVo` 连创建时间
    都不回，摆出来只会是两个填了不生效的参数。
    """

    client_id: str | None = Field(None, alias="clientId", max_length=CLIENT_ID_MAX_LENGTH)
    client_key: str | None = Field(None, alias="clientKey", max_length=CLIENT_KEY_MAX_LENGTH)
    status: Status | None = None

    @model_validator(mode="after")
    def _validate_sort_fields(self) -> ClientFilterQuery:
        self.check_sort_fields(_SORT_FIELDS)
        return self

    def to_criteria(self) -> ClientCriteria:
        return ClientCriteria(
            client_id=self.client_id,
            client_key=self.client_key,
            status=self.status,
            sort=self.to_sort(),
        )
