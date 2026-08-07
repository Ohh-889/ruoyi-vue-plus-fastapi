"""参数导出文件的一行，字段顺序就是列顺序。

表头文案沿用 RuoYi SysConfigVo 上那几个 `@ExcelProperty`，两边导出的文件对得上。

这些表头跟着接口版本走，出 v2 时另建一份，v1 的表头不动。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel

from app.core.excel import Column
from app.modules.config.api.labels import ConfigLabels
from app.modules.config.service import ConfigView

_DATE_FORMAT = "yyyy-mm-dd hh:mm:ss"


class ConfigExportRow(BaseModel):
    """导出的一行。

    "系统内置"导的是文案不是 `Y` / `N`：导出文件是给人看的。
    """

    config_id: Annotated[int, Column("参数主键", width=10)]
    config_name: Annotated[str, Column("参数名称", width=24)]
    config_key: Annotated[str, Column("参数键名", width=30)]
    config_value: Annotated[str, Column("参数键值", width=30)]
    config_type: Annotated[str, Column("系统内置", width=10)]
    remark: Annotated[str | None, Column("备注", width=30)]
    created_at: Annotated[datetime | None, Column("创建时间", fmt=_DATE_FORMAT)]

    @classmethod
    def from_view(cls, view: ConfigView, labels: ConfigLabels) -> ConfigExportRow:
        return cls(
            config_id=view.id,
            config_name=view.config_name,
            config_key=view.config_key,
            config_value=view.config_value,
            config_type=labels.of_yes_no(view.config_type),
            remark=view.remark,
            created_at=view.created_at,
        )
