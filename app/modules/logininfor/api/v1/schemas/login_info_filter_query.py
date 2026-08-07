"""登录日志的筛选条件，不含分页。

导出接口直接收它：导出的是筛选条件命中的全部数据，分页参数收下来也不会生效。列表接口收
`LoginInfoListQuery`，那个在这些字段之上加了分页。
"""

from __future__ import annotations

from pydantic import Field, model_validator

from app.core.pagination import RuoYiBaseQuery, SortQuery
from app.core.serialization import to_database_time
from app.modules.logininfor.constants import (
    IP_MAX_LENGTH,
    USERNAME_MAX_LENGTH,
    LoginStatus,
)
from app.modules.logininfor.listing import LoginInfoCriteria

# 能拿来排序的字段。前端传别的名字直接 422，不去猜它想排哪一列——猜错了返回的是另一种顺序，
# 而不是一个错。
_SORT_FIELDS = {"infoId", "userName", "ipaddr", "status", "loginTime"}


class LoginInfoFilterQuery(SortQuery, RuoYiBaseQuery):
    """登录日志支持的筛选项，对应 RuoYi SysLogininforBo。

    时间区间筛的是 `login_time`（这条日志记的那次登录），不是审计列上的创建时间——这张表没有
    审计列，写入时间就是登录时间。
    """

    ipaddr: str | None = Field(None, max_length=IP_MAX_LENGTH, description="登录IP，模糊匹配")
    user_name: str | None = Field(
        None, alias="userName", max_length=USERNAME_MAX_LENGTH, description="用户账号，模糊匹配"
    )
    status: LoginStatus | None = Field(None, description="登录状态（0成功 1失败）")

    @model_validator(mode="after")
    def _validate_sort_fields(self) -> LoginInfoFilterQuery:
        self.check_sort_fields(_SORT_FIELDS)
        return self

    def to_criteria(self) -> LoginInfoCriteria:
        return LoginInfoCriteria(
            ipaddr=self.ipaddr,
            user_name=self.user_name,
            status=self.status,
            logged_from=to_database_time(self.range_begin),
            logged_to=to_database_time(self.range_end),
            sort=self.to_sort(),
        )
