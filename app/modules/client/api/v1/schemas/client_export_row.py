"""客户端导出文件的一行，字段顺序就是列顺序。

表头文案沿用 RuoYi SysClientVo 上那几个 `@ExcelProperty`，两边导出的文件对得上。没标
`@ExcelProperty` 的字段（`grantType`、`deviceType`）不导出，和 `@ExcelIgnoreUnannotated` 一致。

授权类型导的是逗号拼起来的字符串。RuoYi 那边这一列在导出时是空的（`queryList` 没有像列表那样
把 `grantType` 切成 `grantTypeList`），空着一列没有任何意义。

这些表头跟着接口版本走，出 v2 时另建一份，v1 的表头不动。
"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel

from app.core.excel import Column
from app.modules.client.api.labels import ClientLabels
from app.modules.client.constants import GRANT_TYPE_SEPARATOR
from app.modules.client.service import ClientView


class ClientExportRow(BaseModel):
    """导出的一行。

    状态导的是文案不是编号：导出文件是给人看的，一列 "0"、"1" 谁都读不懂。
    """

    id: Annotated[int, Column("id", width=10)]
    client_id: Annotated[str | None, Column("客户端id", width=36)]
    client_key: Annotated[str | None, Column("客户端key", width=16)]
    client_secret: Annotated[str | None, Column("客户端秘钥", width=24)]
    grant_types: Annotated[str, Column("授权类型", width=24)]
    active_timeout: Annotated[int, Column("token活跃超时时间", width=20)]
    timeout: Annotated[int, Column("token固定超时时间", width=20)]
    status: Annotated[str, Column("状态", width=10)]

    @classmethod
    def from_view(cls, view: ClientView, labels: ClientLabels) -> ClientExportRow:
        return cls(
            id=view.id,
            client_id=view.client_id,
            client_key=view.client_key,
            client_secret=view.client_secret,
            grant_types=GRANT_TYPE_SEPARATOR.join(view.grant_types),
            active_timeout=view.active_timeout,
            timeout=view.timeout,
            status=labels.of_status(view.status),
        )
