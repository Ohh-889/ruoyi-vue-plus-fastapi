"""装配：把存储配置那条用例需要的东西接上。

文件那条在模块根的 `dependencies.py`：user 模块存头像要用它，跨模块拿不到 `api/`。配置这条
只有本模块的两个路由用，留在这里。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import RedisDep, SessionDep
from app.modules.oss.cache import OssConfigCache
from app.modules.oss.repository import OssConfigRepository
from app.modules.oss.service import OssConfigService


def get_oss_config_service(session: SessionDep, redis: RedisDep) -> OssConfigService:
    # service 和仓储共用这一个会话对象，事务边界因此落在用例上
    return OssConfigService(session, OssConfigRepository(session), OssConfigCache(redis))


OssConfigServiceDep = Annotated[OssConfigService, Depends(get_oss_config_service)]
