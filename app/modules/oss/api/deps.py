"""装配：把两个 service 需要的东西接上。全模块唯一一处。

不建模块根的 `dependencies.py`：目前没有别的模块调用 oss。哪天用户头像、公告附件要拿文件
时再建，那时把 `get_oss_service` 整个搬过去，`api/deps.py` 只留 import。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import RedisDep, SessionDep, StorageFactoryDep
from app.config import get_settings
from app.modules.oss.cache import OssConfigCache
from app.modules.oss.repository import OssConfigRepository, OssRepository
from app.modules.oss.service import OssConfigService, OssService
from app.modules.oss.storage import OssStorageResolver

_BYTES_PER_MB = 1024 * 1024


def get_oss_service(session: SessionDep, redis: RedisDep, factory: StorageFactoryDep) -> OssService:
    # service、仓储和 resolver 共用这一个会话对象，事务边界因此落在用例上
    return OssService(
        session,
        OssRepository(session),
        OssStorageResolver(OssConfigRepository(session), OssConfigCache(redis), factory),
        max_upload_bytes=int(get_settings().oss_max_upload_mb * _BYTES_PER_MB),
    )


def get_oss_config_service(session: SessionDep, redis: RedisDep) -> OssConfigService:
    return OssConfigService(session, OssConfigRepository(session), OssConfigCache(redis))


OssServiceDep = Annotated[OssService, Depends(get_oss_service)]
OssConfigServiceDep = Annotated[OssConfigService, Depends(get_oss_config_service)]
