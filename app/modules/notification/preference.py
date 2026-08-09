"""渠道偏好：读出完整矩阵（默认值 + 用户覆盖 + 锁定标记），写回单项。

# 为什么读要返回完整矩阵

存储是**稀疏**的（只存用户改过的项），但界面要画一张完整的表。让前端拿着默认矩阵自己合并
的话，默认值就有了两份定义 —— 后端改了默认，前端不跟着改就对不上，而且谁都不知道对不上。

# locked 必须由服务端说

哪些渠道不可关是**系统策略**（security 类的站内和邮件不可关）。前端硬编码的话，两边对不上
时用户能关掉一个"其实关不掉"的渠道，然后抱怨设置没生效。这里把 locked 一起回给前端，
前端只负责把开关置灰。

写回时也再挡一道：locked 的组合直接拒绝，不能靠前端不发请求。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notification.constants import Channel, Intent, PreferenceState
from app.modules.notification.exceptions import PreferenceLocked
from app.modules.notification.repository import PreferenceRepository
from app.modules.notification.rules import DEFAULT_PREFERENCES, LOCKED_CHANNELS


@dataclass(frozen=True, slots=True)
class PreferenceCell:
    intent: str
    channel: str
    state: str
    locked: bool


class PreferenceService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repo = PreferenceRepository(session)

    async def matrix(self, user_id: int) -> list[PreferenceCell]:
        """完整矩阵：默认值叠加用户覆盖，并标出哪些是锁定的。"""
        overrides = await self._repo.of_user(user_id)
        cells: list[PreferenceCell] = []
        for intent, defaults in DEFAULT_PREFERENCES.items():
            locked = LOCKED_CHANNELS.get(intent, frozenset())
            for channel, default_state in defaults.items():
                if channel is Channel.INAPP:
                    # 站内不进偏好表：它是唯一真相，已读态得有地方存，所以恒定写入。
                    # 摆一个关不掉的开关只会让人以为自己能关。
                    continue
                is_locked = channel in locked
                state = (
                    default_state
                    if is_locked
                    else overrides.get((intent.value, channel.value), default_state)
                )
                cells.append(
                    PreferenceCell(
                        intent=intent.value,
                        channel=channel.value,
                        state=state,
                        locked=is_locked,
                    )
                )
        return cells

    async def put(
        self, user_id: int, intent: Intent, channel: Channel, state: PreferenceState
    ) -> list[PreferenceCell]:
        """改一项，返回改完之后的完整矩阵（省掉前端再拉一次）。"""
        if channel is Channel.INAPP:
            raise PreferenceLocked(intent.value, channel.value)
        if channel in LOCKED_CHANNELS.get(intent, frozenset()):
            # 服务端也要挡：只靠前端置灰的话，直接调接口就绕过去了
            raise PreferenceLocked(intent.value, channel.value)

        await self._repo.put(user_id, intent.value, channel.value, state.value)
        await self._session.commit()
        return await self.matrix(user_id)
