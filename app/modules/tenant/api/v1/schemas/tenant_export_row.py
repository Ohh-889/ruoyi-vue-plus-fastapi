"""租户导出文件的一行，字段顺序就是列顺序。

表头文案沿用 RuoYi SysTenantVo 上那几个 `@ExcelProperty`，两边导出的文件对得上。

这些表头跟着接口版本走，出 v2 时另建一份，v1 的表头不动。
"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel

from app.core.excel import Column
from app.core.serialization import format_datetime
from app.modules.tenant.api.labels import TenantLabels
from app.modules.tenant.service import TenantView


class TenantExportRow(BaseModel):
    """导出的一行。

    状态导的是文案不是编号：导出文件是给人看的，一列 "0"、"1" 谁都读不懂。

    过期时间导成字符串而不是 datetime：留空表示永不过期，而 Excel 的空单元格和"1970 年"
    在一列日期里长得太像，容易被当成数据出错。
    """

    id: Annotated[int, Column("id", width=10)]
    tenant_id: Annotated[str, Column("租户编号", width=12)]
    contact_user_name: Annotated[str | None, Column("联系人", width=12)]
    contact_phone: Annotated[str | None, Column("联系电话", width=16)]
    company_name: Annotated[str | None, Column("企业名称", width=24)]
    license_number: Annotated[str | None, Column("统一社会信用代码", width=24)]
    address: Annotated[str | None, Column("地址", width=30)]
    intro: Annotated[str | None, Column("企业简介", width=30)]
    domain: Annotated[str | None, Column("域名", width=20)]
    remark: Annotated[str | None, Column("备注", width=20)]
    package_id: Annotated[int | None, Column("租户套餐编号", width=14)]
    expire_time: Annotated[str | None, Column("过期时间", width=20)]
    account_count: Annotated[int, Column("用户数量", width=12)]
    status: Annotated[str, Column("租户状态", width=10)]

    @classmethod
    def from_view(cls, view: TenantView, labels: TenantLabels) -> TenantExportRow:
        return cls(
            id=view.id,
            tenant_id=view.tenant_id,
            contact_user_name=view.contact_user_name,
            contact_phone=view.contact_phone,
            company_name=view.company_name,
            license_number=view.license_number,
            address=view.address,
            intro=view.intro,
            domain=view.domain,
            remark=view.remark,
            package_id=view.package_id,
            expire_time=format_datetime(view.expire_time),
            account_count=view.account_count,
            status=labels.of_status(view.status),
        )
