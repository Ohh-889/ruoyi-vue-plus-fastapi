"""字典类型导出文件的一行，字段顺序就是列顺序。

表头文案沿用 RuoYi SysDictTypeVo 上那几个 `@ExcelProperty`，两边导出的文件对得上。

这些表头跟着接口版本走，出 v2 时另建一份，v1 的表头不动。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel

from app.core.excel import Column
from app.modules.dict.service import DictTypeView

_DATE_FORMAT = "yyyy-mm-dd hh:mm:ss"


class DictTypeExportRow(BaseModel):
    """导出的一行。"""

    dict_id: Annotated[int, Column("字典主键", width=10)]
    dict_name: Annotated[str, Column("字典名称", width=20)]
    dict_type: Annotated[str, Column("字典类型", width=24)]
    remark: Annotated[str | None, Column("备注", width=30)]
    created_at: Annotated[datetime | None, Column("创建时间", fmt=_DATE_FORMAT)]

    @classmethod
    def from_view(cls, view: DictTypeView) -> DictTypeExportRow:
        return cls(
            dict_id=view.id,
            dict_name=view.dict_name,
            dict_type=view.dict_type,
            remark=view.remark,
            created_at=view.created_at,
        )
