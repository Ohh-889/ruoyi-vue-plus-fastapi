"""部门列表和部门树共用的查询条件。"""

from __future__ import annotations

from pydantic import Field

from app.core.pagination import RuoYiBaseQuery
from app.core.serialization import to_database_time
from app.modules.dept.constants import DEPT_CATEGORY_MAX_LENGTH, DEPT_NAME_MAX_LENGTH
from app.modules.dept.listing import DeptCriteria
from app.shared.enums import Status


class DeptQuery(RuoYiBaseQuery):
    """部门查询条件，对应 RuoYi SysDeptBo 里被当成筛选项用的那几个字段。"""

    dept_id: int | None = Field(None, alias="deptId", gt=0)
    parent_id: int | None = Field(None, alias="parentId", ge=0)
    dept_name: str | None = Field(None, alias="deptName", max_length=DEPT_NAME_MAX_LENGTH)
    dept_category: str | None = Field(
        None, alias="deptCategory", max_length=DEPT_CATEGORY_MAX_LENGTH
    )
    status: Status | None = None
    belong_dept_id: int | None = Field(None, alias="belongDeptId", gt=0)

    def to_criteria(self) -> DeptCriteria:
        return DeptCriteria(
            dept_id=self.dept_id,
            parent_id=self.parent_id,
            dept_name=self.dept_name,
            dept_category=self.dept_category,
            status=self.status,
            created_from=to_database_time(self.range_begin),
            created_to=to_database_time(self.range_end),
            belong_dept_id=self.belong_dept_id,
        )
