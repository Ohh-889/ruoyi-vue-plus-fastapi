"""换完头像回给前端的那一个字段。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.user.ports import StoredAvatar


class AvatarResponse(BaseModel):
    """对应 RuoYi SysProfileController 里那个 AvatarVo record。

    只回地址，不回文件 id：前端拿到它就把右上角的头像换掉。**这条地址别存进 localStorage** ——
    私有桶签出来的临时地址几分钟就过期了，下次进页面要重新从个人信息接口拿。
    """

    model_config = ConfigDict(populate_by_name=True)

    img_url: str = Field(alias="imgUrl", description="新头像的访问地址")

    @classmethod
    def from_stored(cls, stored: StoredAvatar) -> AvatarResponse:
        return cls(img_url=stored.url)
