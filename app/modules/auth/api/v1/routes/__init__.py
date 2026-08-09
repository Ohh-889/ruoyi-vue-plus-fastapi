"""认证 v1 路由。

和验证码模块共用 /auth 前缀，FastAPI 按完整路径匹配，不冲突。

拆成两个文件：登录那一组，和在线会话那一组。在线会话有一条声明顺序的约束（见
`online_routes.py`），整段收在自己的文件里就不会被别的路由插进中间。两边路径不重叠，
这里的 include 顺序不影响匹配。

接口层只做三件事：解析入参、调用例、转响应。注册开没开、验证码验不验、令牌认不认，都在
service 里。

用例收发的都是 `credentials/` / `registration.py` / `online/` 里的内部类型，路由里那几行
`to_*()` / `from_*()` 就是契约和用例之间的全部接触面。出 v2 时新建一个 `api/v2/`，用例层
一行不用动。

合并不会把子路由的 route_class 弄丢，操作日志照常采集。tests/modules/auth/test_router.py
会盯着这一点：真丢了的话强退接口全都不进日志，而接口本身照样是 200。
"""

from fastapi import APIRouter

from app.modules.auth.api.v1.routes.auth_routes import router as auth_router
from app.modules.auth.api.v1.routes.online_routes import router as online_router

router = APIRouter(prefix="/auth", tags=["auth"])
router.include_router(auth_router)
router.include_router(online_router)

__all__ = ["router"]
