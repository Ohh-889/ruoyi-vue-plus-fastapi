from fastapi import FastAPI

from app.api.router import router
from app.config import get_settings

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    debug=settings.app_debug,
    version="0.1.0",
)
app.include_router(router, prefix=settings.api_prefix)
