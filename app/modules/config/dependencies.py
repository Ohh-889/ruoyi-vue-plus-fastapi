"""装配：把 `ConfigService` 接上，别的模块要读参数就从这里拿。

在模块根而不是 `api/deps.py`：auth 读注册开关、user 读导入的初始密码，都要这个别名，而
`api/` 是本模块的私有面。展示用的标签留在 `api/deps.py`。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import RedisDep, SessionDep
from app.modules.config.cache import ConfigCache
from app.modules.config.repository import ConfigRepository
from app.modules.config.service import ConfigService


def get_config_service(session: SessionDep, redis: RedisDep) -> ConfigService:
    # service 和仓储共用这一个会话对象，事务边界因此落在用例上
    return ConfigService(session, ConfigRepository(session), ConfigCache(redis))


# 读参数用 `value_of` / `flag_of`，两个都按当前租户上下文取值——登录之前的路径要自己用
# `tenant_scope()` 圈出租户
ConfigServiceDep = Annotated[ConfigService, Depends(get_config_service)]
