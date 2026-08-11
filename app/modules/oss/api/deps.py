"""装配：把两个 service 需要的东西接上。全模块唯一一处。

不建模块根的 `dependencies.py`：目前没有别的模块调用 oss。哪天用户头像、公告附件要拿文件
时再建，那时把 `get_oss_service` 整个搬过去，`api/deps.py` 只留 import。

接用户模块的用例入口，不是它的仓储：文件列表要把审计列上的 create_by 显示成账号名，
`sys_user` 在那边。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import RedisDep, SessionDep, StorageFactoryDep
from app.config import get_settings
from app.modules.oss.cache import OssConfigCache, PendingUploadCache
from app.modules.oss.repository import OssConfigRepository, OssRepository
from app.modules.oss.service import OssConfigService, OssService
from app.modules.oss.storage import OssStorageResolver
from app.modules.user.dependencies import UserServiceDep


def get_oss_service(
    session: SessionDep, redis: RedisDep, factory: StorageFactoryDep, users: UserServiceDep
) -> OssService:
    # service、仓储和 resolver 共用这一个会话对象，事务边界因此落在用例上
    settings = get_settings()
    return OssService(
        session,
        OssRepository(session),
        OssStorageResolver(OssConfigRepository(session), OssConfigCache(redis), factory),
        users,
        PendingUploadCache(redis),
        max_upload_bytes=int(settings.oss_max_upload_size),
        direct_max_bytes=int(settings.oss_direct_upload_max_size),
    )


def get_oss_config_service(session: SessionDep, redis: RedisDep) -> OssConfigService:
    return OssConfigService(session, OssConfigRepository(session), OssConfigCache(redis))


OssServiceDep = Annotated[OssService, Depends(get_oss_service)]
OssConfigServiceDep = Annotated[OssConfigService, Depends(get_oss_config_service)]
