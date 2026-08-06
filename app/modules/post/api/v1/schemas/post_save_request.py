"""新增岗位的请求体。修改岗位在它基础上加一个 id，见 `post_update_request.py`。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.post.constants import (
    POST_CATEGORY_MAX_LENGTH,
    POST_CODE_MAX_LENGTH,
    POST_NAME_MAX_LENGTH,
    REMARK_MAX_LENGTH,
)
from app.modules.post.service import PostDraft
from app.shared.enums import Status


class PostSaveRequest(BaseModel):
    """新增岗位的请求体，对应 RuoYi SysPostBo。"""

    model_config = ConfigDict(populate_by_name=True)

    dept_id: int = Field(alias="deptId", gt=0, description="所属部门")
    post_code: str = Field(
        alias="postCode", min_length=1, max_length=POST_CODE_MAX_LENGTH, description="岗位编码"
    )
    post_name: str = Field(
        alias="postName", min_length=1, max_length=POST_NAME_MAX_LENGTH, description="岗位名称"
    )
    post_category: str | None = Field(
        None, alias="postCategory", max_length=POST_CATEGORY_MAX_LENGTH, description="岗位类别编码"
    )
    post_sort: int = Field(alias="postSort", ge=0, description="同部门里的显示顺序")
    status: Status = Status.NORMAL
    remark: str | None = Field(None, max_length=REMARK_MAX_LENGTH)

    def to_draft(self) -> PostDraft:
        return PostDraft(
            dept_id=self.dept_id,
            post_code=self.post_code,
            post_name=self.post_name,
            post_sort=self.post_sort,
            post_category=self.post_category,
            status=self.status,
            remark=self.remark,
        )
