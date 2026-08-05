"""部门模块 v1 的查询参数和响应。"""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.pagination import RuoYiBaseQuery
from app.core.serialization import serialize_long
from app.modules.dept.constants import DEPT_NAME_MAX_LENGTH
from app.modules.dept.service import DeptTreeCriteria, DeptTreeNode
from app.shared.enums import Status


class DeptTreeQuery(RuoYiBaseQuery):
    """用户管理部门树的查询条件，对应 RuoYi SysDeptBo。"""

    dept_id: int | None = Field(None, alias="deptId", gt=0)
    parent_id: int | None = Field(None, alias="parentId", ge=0)
    dept_name: str | None = Field(None, alias="deptName", max_length=DEPT_NAME_MAX_LENGTH)
    dept_category: str | None = Field(None, alias="deptCategory", max_length=100)
    status: Status | None = None
    belong_dept_id: int | None = Field(None, alias="belongDeptId", gt=0)

    @model_validator(mode="after")
    def _validate_time_range(self) -> DeptTreeQuery:
        if (
            self.range_begin is not None
            and self.range_end is not None
            and self.range_begin > self.range_end
        ):
            raise ValueError("开始时间不能晚于结束时间")
        return self

    def to_criteria(self) -> DeptTreeCriteria:
        return DeptTreeCriteria(
            dept_id=self.dept_id,
            parent_id=self.parent_id,
            dept_name=self.dept_name,
            dept_category=self.dept_category,
            status=self.status,
            created_from=_database_time(self.range_begin),
            created_to=_database_time(self.range_end),
            belong_dept_id=self.belong_dept_id,
        )


class DeptTreeResponse(BaseModel):
    """对齐 RuoYi Hutool Tree 的部门下拉树节点。"""

    model_config = ConfigDict(populate_by_name=True)

    id: int | str
    parent_id: int | str = Field(alias="parentId")
    label: str
    weight: int
    disabled: bool
    children: list[DeptTreeResponse] | None = None

    @classmethod
    def from_node(cls, node: DeptTreeNode) -> DeptTreeResponse:
        return cls(
            id=serialize_long(node.id),
            parent_id=serialize_long(node.parent_id),
            label=node.label,
            weight=node.weight,
            disabled=node.disabled,
            children=[cls.from_node(child) for child in node.children] or None,
        )


def _database_time(value: datetime | None) -> datetime | None:
    if value is None or value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)
