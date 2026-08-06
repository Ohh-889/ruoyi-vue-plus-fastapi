"""给用户授权角色的入参。"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.user.constants import MAX_BINDING_IDS

_ID_LIST = re.compile(r"^\d+(,\d+)*$")


class UserAuthRoleQuery(BaseModel):
    """`PUT /system/user/authRole` 的查询参数。

    RuoYi 这条走的是 `@RequestParam`（不是 `@RequestBody`），所以参数在查询串上而不是请求体
    里。角色 id 可以重复传，也可以在一个参数里用逗号隔开。

    一个都不传表示把这个人的角色全摘掉，这也是 RuoYi 前端清空穿梭框后提交的样子。
    """

    model_config = ConfigDict(populate_by_name=True)

    user_id: int = Field(alias="userId", gt=0, description="用户ID")
    role_ids: list[str] = Field(
        default_factory=list, alias="roleIds", description="角色ID，可重复传或逗号分隔"
    )

    @field_validator("role_ids")
    @classmethod
    def _validate_role_ids(cls, value: list[str]) -> list[str]:
        """格式在这里卡住，端点里的 int() 就不会抛出来变成 500。

        空串先丢掉再校验：前端把穿梭框清空后发的是 `roleIds=`，Spring 的 `Long[]` 把它绑成
        空数组，这边不特殊处理就成了 422，而"摘掉全部角色"这个操作从此做不了。
        """
        items = [item for item in value if item]
        if any(_ID_LIST.fullmatch(item) is None for item in items):
            raise ValueError("角色 ID 必须是逗号分隔的正整数")
        if sum(item.count(",") + 1 for item in items) > MAX_BINDING_IDS:
            raise ValueError(f"一次最多传 {MAX_BINDING_IDS} 个角色 ID")
        return items

    def to_role_ids(self) -> tuple[int, ...]:
        """把查询参数上的角色 id 拍平成一串。格式由上面那道校验先过了一遍。"""
        return tuple(int(part) for item in self.role_ids for part in item.split(","))
