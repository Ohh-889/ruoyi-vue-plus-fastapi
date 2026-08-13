"""装配：把文件那条用例需要的东西接上。别的模块要存文件就从这里拿。

在模块根而不是 `api/deps.py`：user 模块的个人中心要把头像落进对象存储，`api/` 是本模块的
私有面，跨模块拿不到。存储配置那条用例只有本模块自己的路由用，仍然留在 `api/deps.py`。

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
from app.modules.oss.service import OssService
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


OssServiceDep = Annotated[OssService, Depends(get_oss_service)]
