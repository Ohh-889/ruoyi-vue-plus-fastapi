from fastapi import APIRouter
from starlette.responses import PlainTextResponse

from app.config import get_settings

# route_class 不会从父路由继承下来，每个定义 endpoint 的 router 都要自己声明；
# 没标 @oper_log 的接口走的还是原始 handler，零开销。
router = APIRouter(tags=["general"])
settings = get_settings()


@router.get("/", response_class=PlainTextResponse)
async def root() -> str:
    return f"欢迎使用{settings.app_name}后台管理框架，请通过前端地址访问。"
