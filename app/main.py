from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.router import router
from app.config import get_settings
from app.core.redis import close_redis_client, get_redis_client

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    get_redis_client()  # 提前建好连接池，配置有问题在启动时就暴露
    try:
        yield
    finally:
        await close_redis_client()


app = FastAPI(
    title=settings.app_name,
    debug=settings.app_debug,
    version="0.1.0",
    lifespan=lifespan,
)
app.include_router(router, prefix=settings.api_prefix)
