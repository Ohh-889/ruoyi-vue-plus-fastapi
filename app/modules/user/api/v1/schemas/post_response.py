"""用户表单里那份岗位候选。

和岗位模块自己那份长得一样，重新声明一遍的理由见 `role_response.py`。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import format_datetime, serialize_long
from app.modules.post.service import PostView


class PostResponse(BaseModel):
    """一个岗位，对应 RuoYi SysPostVo。"""

    model_config = ConfigDict(populate_by_name=True)

    post_id: int | str = Field(alias="postId")
    dept_id: int | str = Field(alias="deptId")
    post_code: str = Field(alias="postCode")
    post_name: str = Field(alias="postName")
    post_category: str | None = Field(None, alias="postCategory")
    post_sort: int = Field(alias="postSort")
    status: str
    remark: str | None = None
    create_time: str | None = Field(None, alias="createTime")
    dept_name: str = Field(alias="deptName")

    @classmethod
    def from_view(cls, view: PostView) -> PostResponse:
        return cls(
            post_id=serialize_long(view.id),
            dept_id=serialize_long(view.dept_id),
            post_code=view.post_code,
            post_name=view.post_name,
            post_category=view.post_category,
            post_sort=view.post_sort,
            status=view.status,
            remark=view.remark,
            create_time=format_datetime(view.created_at),
            dept_name=view.dept_name,
        )
