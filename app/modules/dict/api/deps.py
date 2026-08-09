"""装配：本模块路由要的标签依赖。

两个 service 的装配不在这里，在模块根的 `dependencies.py`——八个模块要拿
`DictDataServiceDep`，理由写在那个文件上。这里从那边再导出，本模块的路由和测试照旧从
`api/deps` 拿，`dependency_overrides` 的 key 也还是同一个函数对象。

标签只有导出接口用得着，它依赖 `api/labels.py`，所以留在 api 层。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.modules.dict.api.labels import DictLabels, load_dict_labels
from app.modules.dict.dependencies import (
    DictDataServiceDep,
    DictTypeServiceDep,
    get_dict_data_service,
    get_dict_type_service,
)

__all__ = [
    "DictDataServiceDep",
    "DictLabelsDep",
    "DictTypeServiceDep",
    "get_dict_data_service",
    "get_dict_labels",
    "get_dict_type_service",
]


async def get_dict_labels(dicts: DictDataServiceDep) -> DictLabels:
    return await load_dict_labels(dicts)


DictLabelsDep = Annotated[DictLabels, Depends(get_dict_labels)]
