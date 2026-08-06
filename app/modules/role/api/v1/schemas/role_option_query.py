"""角色下拉框的查询条件。"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.role.constants import MAX_OPTION_IDS

_ID_LIST = re.compile(r"^\d+(,\d+)*$")


class RoleOptionQuery(BaseModel):
    """`GET /system/role/optionselect` 的入参，对应 RuoYi 那个 `@RequestParam Long[] roleIds`。

    角色 id 可以重复传，也可以在一个参数里用逗号隔开——Spring 的 `Long[]` 两种都收，前端两种
    写法都出现过。一个都不传表示不限定，回全部没停用的角色。
    """

    model_config = ConfigDict(populate_by_name=True)

    role_ids: list[str] | None = Field(
        None, alias="roleIds", description="角色ID，可重复传或逗号分隔"
    )

    @field_validator("role_ids")
    @classmethod
    def _validate_role_ids(cls, value: list[str] | None) -> list[str] | None:
        """格式在这里卡住，端点里的 int() 就不会抛出来变成 500。"""
        if value is None:
            return None
        if any(_ID_LIST.fullmatch(item) is None for item in value):
            raise ValueError("角色 ID 必须是逗号分隔的正整数")
        if sum(item.count(",") + 1 for item in value) > MAX_OPTION_IDS:
            raise ValueError(f"一次最多传 {MAX_OPTION_IDS} 个角色 ID")
        return value

    def to_role_ids(self) -> tuple[int, ...] | None:
        """把查询参数上的角色 id 拍平成一串。没传给 None，表示不限定。"""
        if self.role_ids is None:
            return None
        return tuple(int(part) for item in self.role_ids for part in item.split(","))
