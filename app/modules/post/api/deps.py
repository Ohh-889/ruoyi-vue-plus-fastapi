"""装配：本模块路由要的标签依赖。

`PostService` 的装配不在这里，在模块根的 `dependencies.py`（user 模块要拿它），理由写在那个
文件上。这里从那边再导出，本模块的路由和测试照旧从 `api/deps` 拿。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.modules.dict.dependencies import DictDataServiceDep
from app.modules.post.api.labels import PostLabels, load_post_labels
from app.modules.post.dependencies import PostServiceDep, get_post_service

__all__ = [
    "PostLabelsDep",
    "PostServiceDep",
    "get_post_labels",
    "get_post_service",
]


async def get_post_labels(dicts: DictDataServiceDep) -> PostLabels:
    return await load_post_labels(dicts)


PostLabelsDep = Annotated[PostLabels, Depends(get_post_labels)]
