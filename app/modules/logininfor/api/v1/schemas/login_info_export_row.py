"""导出文件的一行，字段顺序就是列顺序。

表头文案沿用 RuoYi SysLogininforVo 上那几个 `@ExcelProperty`，两边导出的文件对得上。没标
`@ExcelProperty` 的 `tenantId` 不导出，和 `@ExcelIgnoreUnannotated` 一致 —— 导出文件会被
下载、转发、留在别人的电脑上，里面只应该有列表页已经显示的东西。

这些表头跟着接口版本走，出 v2 时另建一份，v1 的表头不动。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel

from app.core.excel import Column
from app.modules.logininfor.api.labels import LoginInfoLabels
from app.modules.logininfor.service import LoginInfoView

_DATE_FORMAT = "yyyy-mm-dd hh:mm:ss"


class LoginInfoExportRow(BaseModel):
    """导出的一行。

    登录状态和设备类型导的是文案不是编号：导出文件是给人看的，一列 "0"、"1" 谁都读不懂。
    客户端（`clientKey`）不翻译，RuoYi 那边也没给它挂字典，它本来就是给人看的短名。
    """

    info_id: Annotated[int, Column("序号", width=10)]
    user_name: Annotated[str, Column("用户账号")]
    client_key: Annotated[str, Column("客户端", width=14)]
    device_type: Annotated[str, Column("设备类型", width=12)]
    status: Annotated[str, Column("登录状态", width=10)]
    ipaddr: Annotated[str, Column("登录地址", width=18)]
    login_location: Annotated[str, Column("登录地点", width=24)]
    browser: Annotated[str, Column("浏览器", width=16)]
    os: Annotated[str, Column("操作系统", width=16)]
    msg: Annotated[str, Column("提示消息", width=30)]
    login_time: Annotated[datetime | None, Column("访问时间", fmt=_DATE_FORMAT)]

    @classmethod
    def from_view(cls, view: LoginInfoView, labels: LoginInfoLabels) -> LoginInfoExportRow:
        return cls(
            info_id=view.id,
            user_name=view.user_name,
            client_key=view.client_key,
            device_type=labels.of_device_type(view.device_type),
            status=labels.of_status(view.status),
            ipaddr=view.ipaddr,
            login_location=view.login_location,
            browser=view.browser,
            os=view.os,
            msg=view.msg,
            login_time=view.login_time,
        )
