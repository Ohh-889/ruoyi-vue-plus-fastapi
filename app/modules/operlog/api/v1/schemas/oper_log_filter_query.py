"""操作日志的筛选条件，不含分页。

导出接口直接收它：导出的是筛选条件命中的全部数据，分页参数收下来也不会生效。列表接口收
`OperLogListQuery`，那个在这些字段之上加了分页。
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, StringConstraints, model_validator

from app.core.pagination import RuoYiBaseQuery, SortQuery
from app.core.serialization import to_database_time
from app.modules.operlog.constants import (
    OPER_IP_MAX_LENGTH,
    OPER_NAME_MAX_LENGTH,
    TITLE_MAX_LENGTH,
)
from app.modules.operlog.listing import OperLogCriteria

# 能拿来排序的字段。前端传别的名字直接 422，不去猜它想排哪一列——猜错了返回的是另一种顺序，
# 而不是一个错。
_SORT_FIELDS = {
    "operId",
    "title",
    "businessType",
    "operName",
    "operIp",
    "status",
    "operTime",
    "costTime",
}

# 一串业务类型码。可以重复传，也可以在一个参数里用逗号隔开——Spring 的 `Integer[]` 两种都收。
# 正则挂在元素类型上：挂到 Query 上是在约束整个 list，pydantic 会直接抛 TypeError。
BusinessTypeCode = Annotated[str, StringConstraints(pattern=r"^\d+(,\d+)*$")]


class OperLogFilterQuery(SortQuery, RuoYiBaseQuery):
    """操作日志支持的筛选项，对应 RuoYi SysOperLogBo。

    时间区间筛的是操作时间（`oper_time`），不是审计列上的创建时间。这张表没有业务意义上的
    "创建人/创建时间"，一行就是一次操作。

    业务类型和状态收的是数字，取值跟着前端的 sys_oper_type、sys_common_status 字典走。不校验
    它在不在本项目产出的码里面：字典里有我们不产的码（8 生成代码），筛它的正确答案是"查不到"，
    不是 422。
    """

    title: str | None = Field(None, max_length=TITLE_MAX_LENGTH, description="模块标题")
    oper_name: str | None = Field(
        None, alias="operName", max_length=OPER_NAME_MAX_LENGTH, description="操作人员"
    )
    oper_ip: str | None = Field(
        None, alias="operIp", max_length=OPER_IP_MAX_LENGTH, description="主机地址"
    )
    business_type: int | None = Field(None, alias="businessType", ge=0, description="业务类型")
    business_types: list[BusinessTypeCode] | None = Field(
        None, alias="businessTypes", description="业务类型，可重复传或逗号分隔"
    )
    status: int | None = Field(None, ge=0, description="操作状态（0正常 1异常）")

    @model_validator(mode="after")
    def _validate_sort_fields(self) -> OperLogFilterQuery:
        self.check_sort_fields(_SORT_FIELDS)
        return self

    def to_criteria(self) -> OperLogCriteria:
        return OperLogCriteria(
            title=self.title,
            oper_name=self.oper_name,
            oper_ip=self.oper_ip,
            business_type=self.business_type,
            business_types=_parse_codes(self.business_types),
            status=self.status,
            oper_from=to_database_time(self.range_begin),
            oper_to=to_database_time(self.range_end),
            sort=self.to_sort(),
        )


def _parse_codes(raw: list[str] | None) -> tuple[int, ...]:
    """把查询参数上的业务类型码拍平。格式由元素上那个正则先卡过一道。"""
    if raw is None:
        return ()
    return tuple(int(part) for item in raw for part in item.split(","))
