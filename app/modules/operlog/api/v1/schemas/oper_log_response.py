"""一条操作日志的对外表示。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import format_datetime, serialize_long
from app.modules.operlog.service import OperLogView


class OperLogResponse(BaseModel):
    """一条操作日志，对应 RuoYi SysOperLogVo。

    `businessType` / `operatorType` / `status` 是数字，前端拿字典（sys_oper_type、
    sys_common_status）翻译成文案。

    `operParam` / `jsonResult` 落库时截到 4000 字符，所以这里可能是被截断的 JSON。列表接口也
    照常返回它们：前端的详情弹窗直接读这一行，不再回头请求一次。
    """

    model_config = ConfigDict(populate_by_name=True)

    oper_id: int | str = Field(alias="operId")
    tenant_id: str = Field(alias="tenantId")
    title: str
    business_type: int = Field(alias="businessType")
    method: str
    request_method: str = Field(alias="requestMethod")
    operator_type: int = Field(alias="operatorType")
    oper_name: str = Field(alias="operName")
    dept_name: str = Field(alias="deptName")
    oper_url: str = Field(alias="operUrl")
    oper_ip: str = Field(alias="operIp")
    oper_location: str = Field(alias="operLocation")
    oper_param: str = Field(alias="operParam")
    json_result: str = Field(alias="jsonResult")
    status: int
    error_msg: str = Field(alias="errorMsg")
    oper_time: str | None = Field(None, alias="operTime")
    cost_time: int = Field(alias="costTime")

    @classmethod
    def from_view(cls, view: OperLogView) -> OperLogResponse:
        return cls(
            oper_id=serialize_long(view.id),
            tenant_id=view.tenant_id,
            title=view.title,
            business_type=view.business_type,
            method=view.method,
            request_method=view.request_method,
            operator_type=view.operator_type,
            oper_name=view.oper_name,
            dept_name=view.dept_name,
            oper_url=view.oper_url,
            oper_ip=view.oper_ip,
            oper_location=view.oper_location,
            oper_param=view.oper_param,
            json_result=view.json_result,
            status=view.status,
            error_msg=view.error_msg,
            oper_time=format_datetime(view.oper_time),
            cost_time=view.cost_time,
        )
