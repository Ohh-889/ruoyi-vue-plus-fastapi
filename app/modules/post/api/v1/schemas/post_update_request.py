"""修改岗位的请求体。"""

from __future__ import annotations

from pydantic import Field

from app.modules.post.api.v1.schemas.post_save_request import PostSaveRequest


class PostUpdateRequest(PostSaveRequest):
    """新增那份加一个 id。继承是为了让两个请求体的字段一起变，分开写会漏。"""

    post_id: int = Field(alias="postId", gt=0, description="岗位ID")
