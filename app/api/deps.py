"""共享的 FastAPI 依赖。"""

from typing import Annotated

from fastapi import Depends

from app.infra.redis import PrefixedRedis, get_redis_client


def get_redis() -> PrefixedRedis:
    # 只是把单例包一层，好处是测试里可以用 app.dependency_overrides[get_redis] 换掉
    return get_redis_client()


RedisDep = Annotated[PrefixedRedis, Depends(get_redis)]
