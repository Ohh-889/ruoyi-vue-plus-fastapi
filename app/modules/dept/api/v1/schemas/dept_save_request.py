"""新增部门的请求体。修改部门在它基础上加一个 id，见 `dept_update_request.py`。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.dept.constants import (
    DEPT_CATEGORY_MAX_LENGTH,
    DEPT_NAME_MAX_LENGTH,
    EMAIL_MAX_LENGTH,
    EMAIL_PATTERN,
    PHONE_MAX_LENGTH,
    ROOT_DEPT_ID,
)
from app.modules.dept.service import DeptDraft
from app.shared.enums import Status


class DeptSaveRequest(BaseModel):
    """新增部门的请求体，对应 RuoYi SysDeptBo。"""

    model_config = ConfigDict(populate_by_name=True)

    parent_id: int = Field(ROOT_DEPT_ID, alias="parentId", ge=0, description="上级部门ID，0 是顶级")
    dept_name: str = Field(alias="deptName", min_length=1, max_length=DEPT_NAME_MAX_LENGTH)
    dept_category: str | None = Field(
        None, alias="deptCategory", max_length=DEPT_CATEGORY_MAX_LENGTH, description="部门类别编码"
    )
    order_num: int = Field(alias="orderNum", description="同级里的显示顺序")
    # 负责人存的是 sys_user.user_id。这里不校验这个人存不存在：用户是另一个上下文的表，为了
    # 一个只用来显示的关联去跨模块查，等于把两个模块的发版绑死。
    leader: int | None = Field(None, gt=0, description="负责人的用户ID")
    phone: str | None = Field(None, max_length=PHONE_MAX_LENGTH)
    email: str | None = Field(None, pattern=EMAIL_PATTERN, max_length=EMAIL_MAX_LENGTH)
    status: Status = Status.NORMAL

    def to_draft(self) -> DeptDraft:
        return DeptDraft(
            dept_name=self.dept_name,
            order_num=self.order_num,
            parent_id=self.parent_id,
            dept_category=self.dept_category,
            leader=self.leader,
            phone=self.phone,
            email=self.email,
            status=self.status,
        )
