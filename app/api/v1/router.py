"""Aggregates all v1 endpoint routers."""

from fastapi import APIRouter

from app.api.v1.endpoints import general, health, sse, websocket
from app.config import get_settings
from app.modules.auth.api.v1.routes import router as auth_router
from app.modules.cache.api.v1.routes import router as cache_router
from app.modules.captcha.api.v1.routes import router as captcha_router
from app.modules.client.api.v1.routes import router as client_router
from app.modules.config.api.v1.routes import router as config_router
from app.modules.dept.api.v1.routes import router as dept_router
from app.modules.dict.api.v1.routes import router as dict_router
from app.modules.logininfor.api.v1.routes import router as logininfor_router
from app.modules.menu.api.v1.routes import router as menu_router
from app.modules.notice.api.v1.routes import router as notice_router
from app.modules.notification.api.v1.routes import router as notification_router
from app.modules.operlog.api.v1.routes import router as oper_log_router
from app.modules.order.api.v1.routes import router as order_router
from app.modules.post.api.v1.routes import router as post_router
from app.modules.role.api.v1.routes import router as role_router
from app.modules.tenant.api.v1.routes import router as tenant_router
from app.modules.user.api.v1.routes import router as user_router

router = APIRouter()
# 无主接口（不属于任何业务上下文）
router.include_router(general.router)
router.include_router(health.router)
router.include_router(websocket.router)
router.include_router(sse.router)
# 业务模块：路由定义在模块自己的目录里，这里只负责挂载
router.include_router(auth_router)
router.include_router(cache_router)
router.include_router(captcha_router)
router.include_router(client_router)
router.include_router(config_router)
router.include_router(dept_router)
router.include_router(dict_router)
router.include_router(logininfor_router)
router.include_router(menu_router)
router.include_router(notice_router)
router.include_router(notification_router)
router.include_router(oper_log_router)
router.include_router(order_router)
router.include_router(post_router)
router.include_router(role_router)
router.include_router(user_router)
# 租户管理只在多租户部署下存在，对齐 RuoYi 那个
# @ConditionalOnProperty(value = "tenant.enable", havingValue = "true")。单租户部署里所有数据
# 都在默认租户下，摆出一套建租户、切租户的接口只会让人以为隔离已经生效了。
if get_settings().tenant_enabled:
    router.include_router(tenant_router)
