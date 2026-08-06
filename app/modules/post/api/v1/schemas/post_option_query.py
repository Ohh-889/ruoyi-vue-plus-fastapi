"""岗位下拉框的查询条件。"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.post.constants import MAX_OPTION_IDS

_ID_LIST = re.compile(r"^\d+(,\d+)*$")


class PostOptionQuery(BaseModel):
    """`GET /system/post/optionselect` 的入参，对应 RuoYi 那两个 `@RequestParam`。

    岗位 id 可以重复传，也可以在一个参数里用逗号隔开——Spring 的 `Long[]` 两种都收，前端两种
    写法都出现过。
    """

    model_config = ConfigDict(populate_by_name=True)

    post_ids: list[str] | None = Field(
        None, alias="postIds", description="岗位ID，可重复传或逗号分隔"
    )
    dept_id: int | None = Field(None, alias="deptId", gt=0, description="部门id")

    @field_validator("post_ids")
    @classmethod
    def _validate_post_ids(cls, value: list[str] | None) -> list[str] | None:
        """格式在这里卡住，端点里的 int() 就不会抛出来变成 500。"""
        if value is None:
            return None
        if any(_ID_LIST.fullmatch(item) is None for item in value):
            raise ValueError("岗位 ID 必须是逗号分隔的正整数")
        if sum(item.count(",") + 1 for item in value) > MAX_OPTION_IDS:
            raise ValueError(f"一次最多传 {MAX_OPTION_IDS} 个岗位 ID")
        return value

    def to_post_ids(self) -> tuple[int, ...]:
        """把查询参数上的岗位 id 拍平成一串。格式由上面那道校验先过了一遍。"""
        if self.post_ids is None:
            return ()
        return tuple(int(part) for item in self.post_ids for part in item.split(","))
