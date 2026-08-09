"""渠道偏好接口。

`locked` 是**系统策略**，由服务端说，前端只负责把对应开关置灰。前端硬编码的话，两边对不上
时用户能关掉一个"其实关不掉"的渠道，然后抱怨设置没生效。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.notification.constants import Channel, Intent, PreferenceState


class PreferenceItem(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    intent: Intent
    channel: Channel
    state: PreferenceState
    locked: bool = Field(False, description="true 表示系统策略锁定，前端置灰")


class PreferenceResponse(BaseModel):
    """完整矩阵：默认值 + 用户覆盖 + 锁定标记。

    返回完整矩阵而不是"用户改过的那几项"：存储是稀疏的，但界面要画整张表。让前端拿默认值
    自己合并的话，默认值就有了两份定义 —— 后端改了前端不跟着改就对不上，而且谁都不知道。
    """

    items: list[PreferenceItem]

    @classmethod
    def from_cells(cls, cells: list) -> PreferenceResponse:
        return cls(
            items=[
                PreferenceItem(intent=c.intent, channel=c.channel, state=c.state, locked=c.locked)
                for c in cells
            ]
        )


class PreferenceUpdateRequest(BaseModel):
    intent: Intent
    channel: Channel
    state: PreferenceState
