"""装配：本模块路由要的标签依赖。

service 的装配不在这里，在模块根的 `dependencies.py`——auth 模块要拿 `ClientServiceDep`，
理由写在那个文件上。
这里从那边再导出，路由和测试一处拿全，`dependency_overrides` 的 key 还是同一个函数对象。

标签留在 api 层：它依赖 `api/labels.py`，是展示关注点。放回 `dependencies.py` 会让每个
import 本模块装配的人都传递地依赖上本模块的 `api/`，CI 会拦。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.modules.client.api.labels import ClientLabels, load_client_labels
from app.modules.client.dependencies import (
    ClientAdminServiceDep,
    ClientServiceDep,
    get_client_admin_service,
    get_client_service,
)
from app.modules.dict.dependencies import DictDataServiceDep

__all__ = [
    "ClientAdminServiceDep",
    "ClientLabelsDep",
    "ClientServiceDep",
    "get_client_admin_service",
    "get_client_labels",
    "get_client_service",
]


async def get_client_labels(dicts: DictDataServiceDep) -> ClientLabels:
    return await load_client_labels(dicts)


ClientLabelsDep = Annotated[ClientLabels, Depends(get_client_labels)]
