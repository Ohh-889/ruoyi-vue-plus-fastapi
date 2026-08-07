"""导出文件的一行，字段顺序就是列顺序。

表头文案沿用 RuoYi SysPostVo 上那几个 `@ExcelProperty`，两边导出的文件对得上。没标
`@ExcelProperty` 的字段（`deptName`）不导出，和 `@ExcelIgnoreUnannotated` 一致。

这些表头跟着接口版本走，出 v2 时另建一份，v1 的表头不动。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel

from app.core.excel import Column
from app.modules.post.api.labels import PostLabels
from app.modules.post.service import PostView

_DATE_FORMAT = "yyyy-mm-dd hh:mm:ss"


class PostExportRow(BaseModel):
    """导出的一行。

    状态导的是文案不是编号：导出文件是给人看的，一列 "0"、"1" 谁都读不懂。部门导的是 id，
    列表页上那个部门名不在文件里——RuoYi 的 `deptName` 没标 `@ExcelProperty`。
    """

    post_id: Annotated[int, Column("岗位序号", width=10)]
    dept_id: Annotated[int, Column("部门id", width=10)]
    post_code: Annotated[str, Column("岗位编码", width=24)]
    post_name: Annotated[str, Column("岗位名称", width=24)]
    post_category: Annotated[str | None, Column("类别编码", width=24)]
    post_sort: Annotated[int, Column("岗位排序", width=10)]
    status: Annotated[str, Column("状态", width=10)]
    remark: Annotated[str | None, Column("备注", width=30)]
    created_at: Annotated[datetime | None, Column("创建时间", fmt=_DATE_FORMAT)]

    @classmethod
    def from_view(cls, view: PostView, labels: PostLabels) -> PostExportRow:
        return cls(
            post_id=view.id,
            dept_id=view.dept_id,
            post_code=view.post_code,
            post_name=view.post_name,
            post_category=view.post_category,
            post_sort=view.post_sort,
            status=labels.of_status(view.status),
            remark=view.remark,
            created_at=view.created_at,
        )
