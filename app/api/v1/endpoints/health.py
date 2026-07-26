from fastapi import APIRouter

from app.core.operlog import OperLogRoute

router = APIRouter(tags=["health"], route_class=OperLogRoute)


@router.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}
