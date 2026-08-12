"""装配：本模块路由专用的那部分。

`ConfigService` 本身在模块根的 `dependencies.py`——auth 和 user 也要读参数，那个别名不能
待在私有面里。这里只剩展示关注点。

导出时"系统内置"那一列要翻译成中文，文案取自字典模块的用例入口，见 `labels.py`。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.modules.config.api.labels import ConfigLabels, load_config_labels
from app.modules.dict.dependencies import DictDataServiceDep


async def get_config_labels(dicts: DictDataServiceDep) -> ConfigLabels:
    return await load_config_labels(dicts)


ConfigLabelsDep = Annotated[ConfigLabels, Depends(get_config_labels)]
