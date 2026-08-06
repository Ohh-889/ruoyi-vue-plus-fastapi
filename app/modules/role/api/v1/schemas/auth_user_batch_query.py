"""批量授权 / 批量取消授权的入参。"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.role.constants import MAX_AUTH_USER_IDS

_ID_LIST = re.compile(r"^\d+(,\d+)*$")


class AuthUserBatchQuery(BaseModel):
    """`PUT /system/role/authUser/{selectAll,cancelAll}` 的查询参数。

    RuoYi 这两条走的是 `@RequestParam`（不是 `@RequestBody`），所以参数在查询串上而不是请求体
    里。用户 id 可以重复传，也可以在一个参数里用逗号隔开——Spring 的 `Long[]` 两种都收。
    """

    model_config = ConfigDict(populate_by_name=True)

    role_id: int = Field(alias="roleId", gt=0, description="角色ID")
    user_ids: list[str] = Field(alias="userIds", description="用户ID，可重复传或逗号分隔")

    @field_validator("user_ids")
    @classmethod
    def _validate_user_ids(cls, value: list[str]) -> list[str]:
        """格式在这里卡住，端点里的 int() 就不会抛出来变成 500。"""
        if any(_ID_LIST.fullmatch(item) is None for item in value):
            raise ValueError("用户 ID 必须是逗号分隔的正整数")
        if sum(item.count(",") + 1 for item in value) > MAX_AUTH_USER_IDS:
            raise ValueError(f"一次最多传 {MAX_AUTH_USER_IDS} 个用户 ID")
        return value

    def to_user_ids(self) -> tuple[int, ...]:
        """把查询参数上的用户 id 拍平成一串。格式由上面那道校验先过了一遍。"""
        return tuple(int(part) for item in self.user_ids for part in item.split(","))
