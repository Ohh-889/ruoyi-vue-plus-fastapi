"""个人中心改资料的请求体。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.emailaddr import normalize_email
from app.modules.user.constants import (
    EMAIL_MAX_LENGTH,
    EMAIL_PATTERN,
    NICKNAME_MAX_LENGTH,
    PHONE_MAX_LENGTH,
    PHONE_PATTERN,
    Sex,
)
from app.modules.user.service import ProfileDraft


class UserProfileRequest(BaseModel):
    """`PUT /system/user/profile` 的请求体，对应 RuoYi SysUserProfileBo。

    只收这四项。RuoYi 那边把它 `BeanUtil.toBean` 成整个 SysUserBo 再更新，多出来的字段靠
    MyBatis-Plus"null 不更新"兜着；这份契约里那些字段根本不存在，也就没有漏判的可能。

    没有 `userId`：改的是发请求的人自己，id 从会话取。收下它等于给每个登录用户开一条改任何人
    资料的路。
    """

    model_config = ConfigDict(populate_by_name=True)

    nickname: str = Field(
        alias="nickName", min_length=1, max_length=NICKNAME_MAX_LENGTH, description="用户昵称"
    )
    email: str | None = Field(
        None, pattern=EMAIL_PATTERN, max_length=EMAIL_MAX_LENGTH, description="用户邮箱"
    )
    phone: str | None = Field(
        None,
        alias="phonenumber",
        pattern=PHONE_PATTERN,
        max_length=PHONE_MAX_LENGTH,
        description="手机号码",
    )
    sex: Sex = Field(Sex.UNKNOWN, description="用户性别（0男 1女 2未知）")

    # 除了统一大小写，它也把空串转成 None，作用和下面 `_blank_is_absent` 之于手机号一样
    _normalized_email = field_validator("email", mode="before")(normalize_email)

    @field_validator("phone", mode="before")
    @classmethod
    def _blank_is_absent(cls, value: object) -> object:
        """空串当没填。

        个人中心的表单里清空手机号是个正常操作，清空后前端回传的是 `""`；不转成 None 的话它
        会撞上上面那个 pattern，用户看到的是一条 422 而不是"已保存"。RuoYi 那边是 Jakarta 的
        `@Email` 对空串放行，行为对齐它。
        """
        return None if value == "" else value

    def to_draft(self) -> ProfileDraft:
        return ProfileDraft(
            nickname=self.nickname, email=self.email, phone=self.phone, sex=self.sex
        )
