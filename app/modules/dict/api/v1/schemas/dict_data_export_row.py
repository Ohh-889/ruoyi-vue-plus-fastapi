"""字典数据导出文件的一行，字段顺序就是列顺序。

表头文案沿用 RuoYi SysDictDataVo 上那几个 `@ExcelProperty`。`cssClass` 和 `listClass` 没标
`@ExcelProperty`，所以不导出，和 `@ExcelIgnoreUnannotated` 一致——那两列是给前端渲染用的样式名，
导出文件是给人看的。

这些表头跟着接口版本走，出 v2 时另建一份，v1 的表头不动。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel

from app.core.excel import Column
from app.modules.dict.api.labels import DictLabels
from app.modules.dict.service import DictDataView

_DATE_FORMAT = "yyyy-mm-dd hh:mm:ss"


class DictDataExportRow(BaseModel):
    """导出的一行。

    "是否默认"导的是文案不是 `Y` / `N`：导出文件是给人看的。键值那一列照原样导，它本来就是
    要拿去和别处的数据对的。
    """

    dict_code: Annotated[int, Column("字典编码", width=10)]
    dict_sort: Annotated[int, Column("字典排序", width=10)]
    dict_label: Annotated[str, Column("字典标签", width=20)]
    dict_value: Annotated[str, Column("字典键值", width=20)]
    dict_type: Annotated[str, Column("字典类型", width=24)]
    is_default: Annotated[str, Column("是否默认", width=10)]
    remark: Annotated[str | None, Column("备注", width=30)]
    created_at: Annotated[datetime | None, Column("创建时间", fmt=_DATE_FORMAT)]

    @classmethod
    def from_view(cls, view: DictDataView, labels: DictLabels) -> DictDataExportRow:
        return cls(
            dict_code=view.id,
            dict_sort=view.dict_sort,
            dict_label=view.dict_label,
            dict_value=view.dict_value,
            dict_type=view.dict_type,
            is_default=labels.of_yes_no(view.is_default),
            remark=view.remark,
            created_at=view.created_at,
        )
