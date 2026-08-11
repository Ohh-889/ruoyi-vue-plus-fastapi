"""直传传完之后回来登记，只收一个 token。

**这里没有对象 key，也不该有。** key 由签发那一步生成并存进 redis，token 换得回来。收前端
给的 key 就等于让调用方指定登记哪个对象 —— 包括别人已经传好的那些。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class OssConfirmRequest(BaseModel):
    token: str = Field(min_length=1, max_length=64, description="签发凭证时下发的 token")
