"""导出文件的一行，字段顺序就是列顺序。

表头文案沿用 RuoYi SysRoleVo 上那几个 `@ExcelProperty`，两边导出的文件对得上。没标
`@ExcelProperty` 的字段（`flag`、`superAdmin`）不导出，和 `@ExcelIgnoreUnannotated` 一致。

这些表头跟着接口版本走，出 v2 时另建一份，v1 的表头不动。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel

from app.core.excel import Column
from app.modules.role.api.labels import RoleLabels
from app.modules.role.service import RoleView

_DATE_FORMAT = "yyyy-mm-dd hh:mm:ss"


class RoleExportRow(BaseModel):
    """导出的一行。

    数据范围和状态导的是文案不是编号：导出文件是给人看的，一列 "1"、"2" 谁都读不懂。菜单树、
    部门树那两个开关导的是布尔值，和 RuoYi 一样。
    """

    role_id: Annotated[int, Column("角色序号", width=10)]
    role_name: Annotated[str, Column("角色名称")]
    role_key: Annotated[str, Column("角色权限", width=24)]
    role_sort: Annotated[int, Column("角色排序", width=10)]
    data_scope: Annotated[str, Column("数据范围", width=24)]
    menu_check_strictly: Annotated[bool, Column("菜单树选择项是否关联显示", width=26)]
    dept_check_strictly: Annotated[bool, Column("部门树选择项是否关联显示", width=26)]
    status: Annotated[str, Column("角色状态", width=10)]
    remark: Annotated[str | None, Column("备注", width=30)]
    created_at: Annotated[datetime | None, Column("创建时间", fmt=_DATE_FORMAT)]

    @classmethod
    def from_view(cls, view: RoleView, labels: RoleLabels) -> RoleExportRow:
        return cls(
            role_id=view.id,
            role_name=view.role_name,
            role_key=view.role_key,
            role_sort=view.role_sort,
            data_scope=labels.of_data_scope(view.data_scope),
            menu_check_strictly=view.menu_check_strictly,
            dept_check_strictly=view.dept_check_strictly,
            status=labels.of_status(view.status),
            remark=view.remark,
            created_at=view.created_at,
        )
