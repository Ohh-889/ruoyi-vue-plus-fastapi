"""用户下拉框的查询条件。"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.user.constants import MAX_BINDING_IDS

_ID_LIST = re.compile(r"^\d+(,\d+)*$")


class UserOptionQuery(BaseModel):
    """`GET /system/user/optionselect` 的入参，对应 RuoYi 那两个 `@RequestParam`。

    用户 id 可以重复传，也可以在一个参数里用逗号隔开——Spring 的 `Long[]` 两种都收，前端两种
    写法都出现过。两个参数都不传表示不限定，回本租户全部没停用的用户。
    """

    model_config = ConfigDict(populate_by_name=True)

    user_ids: list[str] | None = Field(
        None, alias="userIds", description="用户ID，可重复传或逗号分隔"
    )
    dept_id: int | None = Field(None, alias="deptId", gt=0, description="部门ID")

    @field_validator("user_ids")
    @classmethod
    def _validate_user_ids(cls, value: list[str] | None) -> list[str] | None:
        """格式在这里卡住，端点里的 int() 就不会抛出来变成 500。

        空串先丢掉再校验：前端不选任何人时发的是 `userIds=`，Spring 的 `Long[]` 把它绑成空
        数组，这边不特殊处理就成了 422。
        """
        if value is None:
            return None
        items = [item for item in value if item]
        if any(_ID_LIST.fullmatch(item) is None for item in items):
            raise ValueError("用户 ID 必须是逗号分隔的正整数")
        if sum(item.count(",") + 1 for item in items) > MAX_BINDING_IDS:
            raise ValueError(f"一次最多传 {MAX_BINDING_IDS} 个用户 ID")
        return items

    def to_user_ids(self) -> tuple[int, ...] | None:
        """把查询参数上的用户 id 拍平成一串。没传给 None，表示不限定。"""
        if self.user_ids is None:
            return None
        return tuple(int(part) for item in self.user_ids for part in item.split(","))
