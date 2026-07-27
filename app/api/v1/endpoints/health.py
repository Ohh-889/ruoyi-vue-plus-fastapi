from fastapi import APIRouter
from pydantic import BaseModel

from app.core.operlog import OperLogRoute
from app.core.response import R

router = APIRouter(tags=["health"], route_class=OperLogRoute)


class HealthStatus(BaseModel):
    status: str


# 健康检查也套信封：探针只看 HTTP 状态码，多一层信封对它没有代价，而"除了这个接口之外都统一"
# 这种规则会让每个新来的人都要问一次为什么。统一的规则比聪明的例外便宜。
@router.get("/health", response_model=R[HealthStatus])
async def health_check() -> R[HealthStatus]:
    return R.ok(HealthStatus(status="ok"))
