"""参数导出时"系统内置"那一列的文案。

对应 RuoYi SysConfigVo 上的 `@ExcelDictFormat(dictType = "sys_yes_no")`。取自字典表，和列表页
显示的是同一份：部署方把"否"改成"不是"，导出跟着变，不用改代码。字典里没有这一项时回落到原始
值（`Y` / `N`），一个还没配字典的部署照样导得出东西。

只调 dict 模块的用例入口 `DictDataService`，不碰它的仓储和模型。放在 `api/` 而不是 `api/v1/`：
它装配的是别人的 service，和契约版本无关。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from app.modules.dict.service import DictDataService

YES_NO_DICT_TYPE = "sys_yes_no"


@dataclass(frozen=True, slots=True)
class ConfigLabels:
    """参数导出要用到的文案。

    只有取值 → 文案这一个方向。参数没有导入接口，反向那份没人用，建出来只会跟着字典一起改。
    """

    yes_no: Mapping[str, str]

    def of_yes_no(self, value: str) -> str:
        return self.yes_no.get(value, value)


async def load_config_labels(dicts: DictDataService) -> ConfigLabels:
    rows = await dicts.data_of_type(YES_NO_DICT_TYPE)
    return ConfigLabels(yes_no={row.dict_value: row.dict_label for row in rows})
