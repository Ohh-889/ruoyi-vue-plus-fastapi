"""岗位列表的查询条件。"""

from __future__ import annotations

from pydantic import Field, model_validator

from app.core.pagination import RuoYiBaseQuery, RuoYiPageQuery
from app.core.serialization import to_database_time
from app.modules.post.constants import (
    POST_CATEGORY_MAX_LENGTH,
    POST_CODE_MAX_LENGTH,
    POST_NAME_MAX_LENGTH,
)
from app.modules.post.listing import PostCriteria
from app.shared.enums import Status

# 能拿来排序的字段。前端传别的名字直接 422，不去猜它想排哪一列——猜错了返回的是另一种顺序，
# 而不是一个错。
_SORT_FIELDS = {
    "postId",
    "deptId",
    "postCode",
    "postCategory",
    "postName",
    "postSort",
    "status",
    "createTime",
}


class PostListQuery(RuoYiPageQuery, RuoYiBaseQuery):
    """`GET /system/post/list` 的筛选条件，对应 RuoYi SysPostBo + PageQuery。

    `deptId` 在 SysPostBo 上标着不能为空，那是写入时的校验；查询时它是可选的筛选项。
    """

    post_code: str | None = Field(None, alias="postCode", max_length=POST_CODE_MAX_LENGTH)
    post_category: str | None = Field(
        None, alias="postCategory", max_length=POST_CATEGORY_MAX_LENGTH
    )
    post_name: str | None = Field(None, alias="postName", max_length=POST_NAME_MAX_LENGTH)
    status: Status | None = None
    dept_id: int | None = Field(None, alias="deptId", gt=0, description="只查这一个部门的岗位")
    belong_dept_id: int | None = Field(
        None, alias="belongDeptId", gt=0, description="归属部门，连子部门一起查"
    )

    @model_validator(mode="after")
    def _validate_query(self) -> PostListQuery:
        if (
            self.range_begin is not None
            and self.range_end is not None
            and self.range_begin > self.range_end
        ):
            raise ValueError("开始时间不能晚于结束时间")
        unsupported = [item.field for item in self.to_sort() if item.field not in _SORT_FIELDS]
        if unsupported:
            raise ValueError(f"不支持按 {','.join(unsupported)} 排序")
        return self

    def to_criteria(self) -> PostCriteria:
        return PostCriteria(
            post_code=self.post_code,
            post_category=self.post_category,
            post_name=self.post_name,
            status=self.status,
            dept_id=self.dept_id,
            belong_dept_id=self.belong_dept_id,
            created_from=to_database_time(self.range_begin),
            created_to=to_database_time(self.range_end),
            sort=self.to_sort(),
        )
