"""租户和租户套餐导出时的状态文案。两张表的状态都取自 `sys_normal_disable`，共用这一份。

取自字典表，和列表页显示的是同一份：部署方把"停用"改成"禁用"，导出跟着变，不用改代码。字典里
没有这一项时回落到原始值，一个还没配字典的部署照样导得出东西。

只调 dict 模块的用例入口 `DictDataService`，不碰它的仓储和模型。放在 `api/` 而不是 `api/v1/`：
它装配的是别人的 service，和契约版本无关。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from app.modules.dict.service import DictDataService

STATUS_DICT_TYPE = "sys_normal_disable"


@dataclass(frozen=True, slots=True)
class TenantLabels:
    """导出要用到的文案。

    只有取值 → 文案这一个方向。租户和套餐都没有导入接口，反向那份没人用。
    """

    status: Mapping[str, str]

    def of_status(self, value: str) -> str:
        return self.status.get(value, value)


async def load_tenant_labels(dicts: DictDataService) -> TenantLabels:
    rows = await dicts.data_of_type(STATUS_DICT_TYPE)
    return TenantLabels(status={row.dict_value: row.dict_label for row in rows})
