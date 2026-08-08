"""新增和修改共用的那些字段。

单独一个基类是因为两边**不是**包含关系：新增多了账号、密码、套餐三项，修改多了 id，而修改
恰恰不能带那三项（编号和套餐一辈子不变，账号密码建完就属于 user 上下文了）。让其中一个继承
另一个会拖进不该有的字段，各写一份又迟早分叉。

字段名沿用 RuoYi SysTenantBo，迁过来的前端不用改。
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.modules.tenant.constants import (
    ADDRESS_MAX_LENGTH,
    COMPANY_NAME_MAX_LENGTH,
    CONTACT_PHONE_MAX_LENGTH,
    CONTACT_USER_NAME_MAX_LENGTH,
    DOMAIN_MAX_LENGTH,
    INTRO_MAX_LENGTH,
    LICENSE_NUMBER_MAX_LENGTH,
    REMARK_MAX_LENGTH,
    UNLIMITED_ACCOUNTS,
)
from app.modules.tenant.service import TenantDraft
from app.shared.enums import Status


class TenantProfileRequest(BaseModel):
    """一家企业的资料，新增和修改都要填这些。"""

    model_config = ConfigDict(populate_by_name=True)

    contact_user_name: str = Field(
        alias="contactUserName",
        min_length=1,
        max_length=CONTACT_USER_NAME_MAX_LENGTH,
        description="联系人",
    )
    contact_phone: str = Field(
        alias="contactPhone",
        min_length=1,
        max_length=CONTACT_PHONE_MAX_LENGTH,
        description="联系电话",
    )
    company_name: str = Field(
        alias="companyName",
        min_length=1,
        max_length=COMPANY_NAME_MAX_LENGTH,
        description="企业名称",
    )
    license_number: str | None = Field(
        None,
        alias="licenseNumber",
        max_length=LICENSE_NUMBER_MAX_LENGTH,
        description="统一社会信用代码",
    )
    address: str | None = Field(None, max_length=ADDRESS_MAX_LENGTH, description="地址")
    intro: str | None = Field(None, max_length=INTRO_MAX_LENGTH, description="企业简介")
    domain: str | None = Field(None, max_length=DOMAIN_MAX_LENGTH, description="域名")
    remark: str | None = Field(None, max_length=REMARK_MAX_LENGTH, description="备注")
    expire_time: datetime | None = Field(
        None, alias="expireTime", description="过期时间，留空表示永不过期"
    )
    account_count: int = Field(
        UNLIMITED_ACCOUNTS,
        alias="accountCount",
        ge=UNLIMITED_ACCOUNTS,
        description="用户数量上限，-1 表示不限制",
    )
    status: Status = Field(Status.NORMAL, description="租户状态（0正常 1停用）")

    def to_draft(self) -> TenantDraft:
        return TenantDraft(
            contact_user_name=self.contact_user_name,
            contact_phone=self.contact_phone,
            company_name=self.company_name,
            license_number=self.license_number,
            address=self.address,
            intro=self.intro,
            domain=self.domain,
            remark=self.remark,
            expire_time=self.expire_time,
            account_count=self.account_count,
            status=self.status,
        )
