"""装配：把 service 需要的东西接上。全模块唯一一处。

导出时"系统内置"那一列要翻译成中文，文案取自字典模块的用例入口，见 `labels.py`。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import RedisDep, SessionDep
from app.modules.config.api.labels import ConfigLabels, load_config_labels
from app.modules.config.cache import ConfigCache
from app.modules.config.repository import ConfigRepository
from app.modules.config.service import ConfigService
from app.modules.dict.dependencies import DictDataServiceDep


def get_config_service(session: SessionDep, redis: RedisDep) -> ConfigService:
    # service 和仓储共用这一个会话对象，事务边界因此落在用例上
    return ConfigService(session, ConfigRepository(session), ConfigCache(redis))


ConfigServiceDep = Annotated[ConfigService, Depends(get_config_service)]


async def get_config_labels(dicts: DictDataServiceDep) -> ConfigLabels:
    return await load_config_labels(dicts)


ConfigLabelsDep = Annotated[ConfigLabels, Depends(get_config_labels)]
