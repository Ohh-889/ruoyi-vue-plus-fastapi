"""新增用户的请求体。修改用户在它基础上加一个 id，见 `user_update_request.py`。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.emailaddr import normalize_email
from app.modules.user.constants import (
    EMAIL_MAX_LENGTH,
    EMAIL_PATTERN,
    MAX_BINDING_IDS,
    NICKNAME_MAX_LENGTH,
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    PHONE_MAX_LENGTH,
    PHONE_PATTERN,
    REMARK_MAX_LENGTH,
    USERNAME_MAX_INPUT_LENGTH,
    USERNAME_MIN_INPUT_LENGTH,
    Sex,
)
from app.modules.user.service import UserDraft
from app.shared.enums import Status


class UserSaveRequest(BaseModel):
    """新增用户的请求体，对应 RuoYi SysUserBo。

    `userType` 不收：系统里只有一种用户类型，让它可传等于开出一条把账号改成未知类型的路。
    """

    model_config = ConfigDict(populate_by_name=True)

    username: str = Field(
        alias="userName",
        min_length=USERNAME_MIN_INPUT_LENGTH,
        max_length=USERNAME_MAX_INPUT_LENGTH,
        description="用户账号",
    )
    nickname: str = Field(
        alias="nickName", min_length=1, max_length=NICKNAME_MAX_LENGTH, description="用户昵称"
    )
    password: str | None = Field(
        None,
        min_length=PASSWORD_MIN_LENGTH,
        max_length=PASSWORD_MAX_LENGTH,
        description="初始密码，不传则建成一个还没设过密码、登不进来的账号",
    )
    dept_id: int | None = Field(None, alias="deptId", gt=0, description="部门ID")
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
    status: Status = Field(Status.NORMAL, description="账号状态（0正常 1停用）")
    remark: str | None = Field(None, max_length=REMARK_MAX_LENGTH)
    role_ids: list[int] = Field(
        default_factory=list,
        alias="roleIds",
        max_length=MAX_BINDING_IDS,
        description="授予的角色ID，提交的是勾选后的完整状态",
    )
    post_ids: list[int] = Field(
        default_factory=list,
        alias="postIds",
        max_length=MAX_BINDING_IDS,
        description="授予的岗位ID，提交的是勾选后的完整状态",
    )

    # 先规范化再走 pattern：邮箱要落进唯一索引，大小写不统一等于放两个人进来
    _normalized_email = field_validator("email", mode="before")(normalize_email)

    def to_draft(self) -> UserDraft:
        return UserDraft(
            username=self.username,
            nickname=self.nickname,
            password=self.password,
            dept_id=self.dept_id,
            email=self.email,
            phone=self.phone,
            sex=self.sex,
            status=self.status,
            remark=self.remark,
            role_ids=tuple(self.role_ids),
            post_ids=tuple(self.post_ids),
        )
