"""新增租户套餐的请求体。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.tenant.constants import (
    MAX_PACKAGE_MENU_IDS,
    MENU_ID_SEPARATOR,
    PACKAGE_MENU_IDS_MAX_LENGTH,
    PACKAGE_NAME_MAX_LENGTH,
    PACKAGE_REMARK_MAX_LENGTH,
)
from app.modules.tenant.dto import TenantPackageDraft
from app.shared.enums import Status


class TenantPackageSaveRequest(BaseModel):
    """`POST /system/tenant/package` 的请求体，对应 RuoYi SysTenantPackageBo 的 AddGroup。

    字段名沿用 RuoYi，`menuIds` 同样收数字数组。
    """

    model_config = ConfigDict(populate_by_name=True)

    package_name: str = Field(
        alias="packageName",
        min_length=1,
        max_length=PACKAGE_NAME_MAX_LENGTH,
        description="套餐名称",
    )
    menu_ids: list[int] = Field(
        default_factory=list, alias="menuIds", description="关联菜单id，可以为空"
    )
    remark: str | None = Field(None, max_length=PACKAGE_REMARK_MAX_LENGTH, description="备注")
    menu_check_strictly: bool = Field(
        True, alias="menuCheckStrictly", description="菜单树选择项是否关联显示"
    )
    status: Status = Field(Status.NORMAL, description="状态（0正常 1停用）")

    @field_validator("menu_ids")
    @classmethod
    def _validate_menu_ids(cls, value: list[int]) -> list[int]:
        """卡在这里由 FastAPI 直接回 422。

        真正的上限是 `menu_ids` 那一列的 3000 字符，所以按拼接后的串算长度，不是按个数猜。
        放过去的话数据库会截断或报错：MySQL 非严格模式下是静默截断，接口回"保存成功"而套餐里
        少了几个菜单。
        """
        if any(menu_id <= 0 for menu_id in value):
            raise ValueError("菜单 ID 必须是正整数")
        if len(value) > MAX_PACKAGE_MENU_IDS:
            raise ValueError(f"一个套餐最多关联 {MAX_PACKAGE_MENU_IDS} 个菜单")
        joined = MENU_ID_SEPARATOR.join(str(menu_id) for menu_id in value)
        if len(joined) > PACKAGE_MENU_IDS_MAX_LENGTH:
            raise ValueError(f"关联菜单过多，编码后不能超过 {PACKAGE_MENU_IDS_MAX_LENGTH} 个字符")
        return value

    def to_draft(self) -> TenantPackageDraft:
        return TenantPackageDraft(
            package_name=self.package_name,
            menu_ids=tuple(self.menu_ids),
            remark=self.remark,
            menu_check_strictly=self.menu_check_strictly,
            status=self.status,
        )
