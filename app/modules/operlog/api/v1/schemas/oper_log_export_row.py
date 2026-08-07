"""导出文件的一行，字段顺序就是列顺序。

表头文案沿用 RuoYi SysOperLogVo 上那些 `@ExcelProperty`，两边导出的文件对得上。没标
`@ExcelProperty` 的 `tenantId` 不导出，和 `@ExcelIgnoreUnannotated` 一致 —— 导出文件会被
下载、转发、留在别人的电脑上，里面只应该有列表页已经显示的东西。

这些表头跟着接口版本走，出 v2 时另建一份，v1 的表头不动。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel

from app.core.excel import Column
from app.modules.operlog.api.labels import OperLogLabels
from app.modules.operlog.service import OperLogView

_DATE_FORMAT = "yyyy-mm-dd hh:mm:ss"


class OperLogExportRow(BaseModel):
    """导出的一行。

    业务类型、操作类别、状态导的是文案不是编号：导出文件是给人看的，一列 "0"、"1" 谁都读不懂。

    "消耗时间"的单位是毫秒，表头沿用 RuoYi 的写法，没有把单位写进去 —— 改了两边导出的文件
    就不是同一个格式了。

    请求参数和返回参数落库时已经截到 4000 字符，所以这两列里可能是半截 JSON。照原样导出，
    不在这里再截一刀：排查问题的人要的就是当时记下来的那些字节。
    """

    oper_id: Annotated[int, Column("日志主键", width=10)]
    title: Annotated[str, Column("操作模块", width=16)]
    business_type: Annotated[str, Column("业务类型", width=12)]
    method: Annotated[str, Column("请求方法", width=40)]
    request_method: Annotated[str, Column("请求方式", width=10)]
    operator_type: Annotated[str, Column("操作类别", width=12)]
    oper_name: Annotated[str, Column("操作人员", width=12)]
    dept_name: Annotated[str, Column("部门名称", width=16)]
    oper_url: Annotated[str, Column("请求地址", width=30)]
    oper_ip: Annotated[str, Column("操作地址", width=16)]
    oper_location: Annotated[str, Column("操作地点", width=20)]
    oper_param: Annotated[str, Column("请求参数", width=40)]
    json_result: Annotated[str, Column("返回参数", width=40)]
    status: Annotated[str, Column("状态", width=8)]
    error_msg: Annotated[str, Column("错误消息", width=30)]
    oper_time: Annotated[datetime | None, Column("操作时间", fmt=_DATE_FORMAT)]
    cost_time: Annotated[int, Column("消耗时间", width=10)]

    @classmethod
    def from_view(cls, view: OperLogView, labels: OperLogLabels) -> OperLogExportRow:
        return cls(
            oper_id=view.id,
            title=view.title,
            business_type=labels.of_business_type(view.business_type),
            method=view.method,
            request_method=view.request_method,
            operator_type=labels.of_operator_type(view.operator_type),
            oper_name=view.oper_name,
            dept_name=view.dept_name,
            oper_url=view.oper_url,
            oper_ip=view.oper_ip,
            oper_location=view.oper_location,
            oper_param=view.oper_param,
            json_result=view.json_result,
            status=labels.of_status(view.status),
            error_msg=view.error_msg,
            oper_time=view.oper_time,
            cost_time=view.cost_time,
        )
