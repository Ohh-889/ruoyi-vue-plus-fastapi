"""性别和状态的字典文案，导出翻成文案、导入再翻回值。

文案取自字典表，和列表页显示的是同一份：部署方把"未知"改成"保密"，导出跟着变，不用改代码。
字典里没有这一项时回落到原始值，一个还没配字典的部署照样导得出东西。

只调 dict 模块的用例入口 `DictDataService`，不碰它的仓储和模型。放在 `api/` 而不是 `api/v1/`
的理由和 `binding.py` 一样：它装配的是别人的 service，和契约版本无关。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from app.modules.dict.service import DictDataService

SEX_DICT_TYPE = "sys_user_sex"
STATUS_DICT_TYPE = "sys_normal_disable"


@dataclass(frozen=True, slots=True)
class DictLabels:
    """一个字典类型的双向映射。"""

    to_label: Mapping[str, str]
    to_value: Mapping[str, str]

    def label(self, value: str) -> str:
        return self.to_label.get(value, value)

    def value(self, text: str | None) -> str | None:
        """文案翻回值。

        认不出来的原样返回，让它去撞行模型的枚举校验：那条路能报出"用户性别：不是有效的
        取值"并带上行号，在这里默默换成默认值的话，用户要等导完看数据才发现填错了。

        填原始值（0 / 1）也认，因为翻回来的这一步找不到才走到原样返回。老系统导出的文件
        里常常就是原始值。
        """
        if text is None:
            return None
        return self.to_value.get(text, text)


@dataclass(frozen=True, slots=True)
class UserLabels:
    """用户导入导出要用到的两个字典。"""

    sex: DictLabels
    status: DictLabels


async def load_user_labels(dicts: DictDataService) -> UserLabels:
    return UserLabels(
        sex=await _labels_of(dicts, SEX_DICT_TYPE),
        status=await _labels_of(dicts, STATUS_DICT_TYPE),
    )


async def _labels_of(dicts: DictDataService, dict_type: str) -> DictLabels:
    rows = await dicts.data_of_type(dict_type)
    return DictLabels(
        to_label={row.dict_value: row.dict_label for row in rows},
        to_value={row.dict_label: row.dict_value for row in rows},
    )
