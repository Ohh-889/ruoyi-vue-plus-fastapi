from fastapi import APIRouter

router = APIRouter()


@router.get("/", tags=["general"])
async def root() -> dict[str, str]:
    return {"message": "skroc-fast is running"}


@router.get("/health", tags=["health"])
async def health_check() -> dict[str, str]:
    return {"status": "ok"}
