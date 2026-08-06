"""角色状态和数据范围的导出文案。

状态取自字典表，和列表页显示的是同一份：部署方把"停用"改成"禁用"，导出跟着变，不用改代码。
字典里没有这一项时回落到原始值，一个还没配字典的部署照样导得出东西。

数据范围不查字典，用模块自己那张常量表，理由写在 `constants.DATA_SCOPE_LABELS` 上。

只调 dict 模块的用例入口 `DictDataService`，不碰它的仓储和模型。放在 `api/` 而不是 `api/v1/`：
它装配的是别人的 service，和契约版本无关。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from app.modules.dict.service import DictDataService
from app.modules.role.constants import DATA_SCOPE_LABELS

STATUS_DICT_TYPE = "sys_normal_disable"


@dataclass(frozen=True, slots=True)
class RoleLabels:
    """角色导出要用到的两份文案。

    只有取值 → 文案这一个方向。角色没有导入接口，反向那份没人用，建出来只会跟着字典一起改。
    """

    status: Mapping[str, str]
    data_scope: Mapping[str, str]

    def of_status(self, value: str) -> str:
        return self.status.get(value, value)

    def of_data_scope(self, value: str) -> str:
        return self.data_scope.get(value, value)


async def load_role_labels(dicts: DictDataService) -> RoleLabels:
    rows = await dicts.data_of_type(STATUS_DICT_TYPE)
    return RoleLabels(
        status={row.dict_value: row.dict_label for row in rows},
        data_scope=DATA_SCOPE_LABELS,
    )
