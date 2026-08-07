"""登录状态和设备类型的导出文案。

取自字典表，和列表页显示的是同一份：部署方把"失败"改成"拒绝"，导出跟着变，不用改代码。
字典里没有这一项时回落到原始值，一个还没配字典的部署照样导得出东西。

登录状态用的是 `sys_common_status`（0 成功 1 失败），不是 `sys_normal_disable`（0 正常
1 停用）—— 两张字典的键一样、文案不一样，配错了导出的每一行都在说另一件事。

只调 dict 模块的用例入口 `DictDataService`，不碰它的仓储和模型。放在 `api/` 而不是 `api/v1/`：
它装配的是别人的 service，和契约版本无关。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from app.modules.dict.service import DictDataService

STATUS_DICT_TYPE = "sys_common_status"
DEVICE_TYPE_DICT_TYPE = "sys_device_type"


@dataclass(frozen=True, slots=True)
class LoginInfoLabels:
    """导出要用到的两份文案。

    只有取值 → 文案这一个方向。登录日志没有导入接口，反向那份没人用，建出来只会跟着字典
    一起改。
    """

    status: Mapping[str, str]
    device_type: Mapping[str, str]

    def of_status(self, value: str) -> str:
        return self.status.get(value, value)

    def of_device_type(self, value: str) -> str:
        return self.device_type.get(value, value)


async def load_login_info_labels(dicts: DictDataService) -> LoginInfoLabels:
    return LoginInfoLabels(
        status=await _labels_of(dicts, STATUS_DICT_TYPE),
        device_type=await _labels_of(dicts, DEVICE_TYPE_DICT_TYPE),
    )


async def _labels_of(dicts: DictDataService, dict_type: str) -> Mapping[str, str]:
    rows = await dicts.data_of_type(dict_type)
    return {row.dict_value: row.dict_label for row in rows}
