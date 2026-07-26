from fastapi import APIRouter

router = APIRouter(tags=["general"])


@router.get("/")
async def root() -> dict[str, str]:
    return {"message": "skroc-fast is running"}
