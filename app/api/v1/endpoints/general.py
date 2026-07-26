from fastapi import APIRouter

from app.core.operlog import OperLogRoute

# route_class 不会从父路由继承下来，每个定义 endpoint 的 router 都要自己声明；
# 没标 @oper_log 的接口走的还是原始 handler，零开销。
router = APIRouter(tags=["general"], route_class=OperLogRoute)


@router.get("/")
async def root() -> dict[str, str]:
    return {"message": "skroc-fast is running"}
