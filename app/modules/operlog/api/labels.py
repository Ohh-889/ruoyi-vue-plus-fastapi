"""业务类型、操作状态、操作类别的导出文案。

前两个取自字典表，和列表页显示的是同一份：部署方把"新增"改成"创建"，导出跟着变，不用改代码。
字典里没有这一项时回落到原始的数字，一个还没配字典的部署照样导得出东西。

操作状态用的是 `sys_common_status`（0 成功 1 失败），不是 `sys_normal_disable`（0 正常
1 停用）—— 两张字典的键一样、文案不一样，配错了导出的每一行都在说另一件事。

操作类别没有字典可查，RuoYi 那边也是写死在注解里的（`readConverterExp`），所以这里带一份
自己的表。

只调 dict 模块的用例入口 `DictDataService`，不碰它的仓储和模型。放在 `api/` 而不是 `api/v1/`：
它装配的是别人的 service，和契约版本无关。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from app.modules.dict.service import DictDataService

BUSINESS_TYPE_DICT_TYPE = "sys_oper_type"
STATUS_DICT_TYPE = "sys_common_status"

# 对应 RuoYi SysOperLogVo 上那句 readConverterExp="0=其它,1=后台用户,2=手机端用户"
OPERATOR_TYPE_LABELS: Mapping[int, str] = {
    0: "其它",
    1: "后台用户",
    2: "手机端用户",
}


@dataclass(frozen=True, slots=True)
class OperLogLabels:
    """导出要用到的文案。

    只有取值 → 文案这一个方向。操作日志没有导入接口，反向那份没人用，建出来只会跟着字典
    一起改。

    字典的键是字符串，表里这三列是整数，所以查表前统一 `str()`。
    """

    business_type: Mapping[str, str]
    status: Mapping[str, str]

    def of_business_type(self, value: int) -> str:
        return self.business_type.get(str(value), str(value))

    def of_status(self, value: int) -> str:
        return self.status.get(str(value), str(value))

    def of_operator_type(self, value: int) -> str:
        return OPERATOR_TYPE_LABELS.get(value, str(value))


async def load_oper_log_labels(dicts: DictDataService) -> OperLogLabels:
    return OperLogLabels(
        business_type=await _labels_of(dicts, BUSINESS_TYPE_DICT_TYPE),
        status=await _labels_of(dicts, STATUS_DICT_TYPE),
    )


async def _labels_of(dicts: DictDataService, dict_type: str) -> Mapping[str, str]:
    rows = await dicts.data_of_type(dict_type)
    return {row.dict_value: row.dict_label for row in rows}
