"""租户套餐导出文件的一行，字段顺序就是列顺序。

表头文案沿用 RuoYi SysTenantPackageVo 上那几个 `@ExcelProperty`，两边导出的文件对得上。

这些表头跟着接口版本走，出 v2 时另建一份，v1 的表头不动。
"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel

from app.core.excel import Column
from app.core.serialization import format_datetime
from app.modules.tenant.api.labels import TenantLabels
from app.modules.tenant.constants import MENU_ID_SEPARATOR
from app.modules.tenant.dto import TenantPackageView


class TenantPackageExportRow(BaseModel):
    """导出的一行。

    菜单 id 在这里拼回逗号串：一格里塞一个数组没有通用的写法，而这一列本来就是给人核对
    "这个套餐配了哪些菜单"用的。接口那边回的仍然是数组。

    状态导的是文案不是编号：导出文件是给人看的，一列 "0"、"1" 谁都读不懂。
    """

    package_id: Annotated[int, Column("租户套餐id", width=14)]
    package_name: Annotated[str | None, Column("套餐名称", width=20)]
    menu_ids: Annotated[str, Column("关联菜单id", width=40)]
    remark: Annotated[str | None, Column("备注", width=20)]
    menu_check_strictly: Annotated[str, Column("菜单树选择项是否关联显示", width=24)]
    status: Annotated[str, Column("状态", width=10)]
    create_time: Annotated[str | None, Column("创建时间", width=20)]

    @classmethod
    def from_view(cls, view: TenantPackageView, labels: TenantLabels) -> TenantPackageExportRow:
        return cls(
            package_id=view.id,
            package_name=view.package_name,
            menu_ids=MENU_ID_SEPARATOR.join(str(menu_id) for menu_id in view.menu_ids),
            remark=view.remark,
            menu_check_strictly="是" if view.menu_check_strictly else "否",
            status=labels.of_status(view.status),
            create_time=format_datetime(view.created_at),
        )
