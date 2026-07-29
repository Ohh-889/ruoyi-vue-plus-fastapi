from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.exception_handlers import register_exception_handlers
from app.api.router import router
from app.config import get_settings
from app.core.exceptions import register_error_mappings
from app.core.operlog import OperLogRecorder, close_recorder, set_recorder
from app.infra.db import close_engine, get_engine, get_session_factory
from app.infra.mail import MAIL_ERROR_MAPPINGS, get_mailer
from app.infra.redis import close_redis_client, get_redis_client
from app.modules.auth.exceptions import AUTH_ERROR_MAPPINGS
from app.modules.captcha.exceptions import CAPTCHA_ERROR_MAPPINGS
from app.modules.client.exceptions import CLIENT_ERROR_MAPPINGS
from app.modules.dept.exceptions import DEPT_ERROR_MAPPINGS
from app.modules.emailcode.exceptions import EMAIL_CODE_ERROR_MAPPINGS
from app.modules.operlog.sink import DbSink
from app.modules.order.api.errors import ORDER_ERROR_MAPPINGS
from app.modules.tenant.exceptions import TENANT_ERROR_MAPPINGS
from app.modules.user.exceptions import USER_ERROR_MAPPINGS

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    get_redis_client()  # 提前建好连接池，配置有问题在启动时就暴露
    get_mailer()  # 同理：TLS 开关冲突这类配置错，要在启动时炸而不是等第一封信
    # 只能暴露连接串本身的语法错误：建引擎不连接，连不上要等第一条 SQL
    get_engine()
    # 操作日志落库。放在这里而不是 import 期：sink 要拿会话工厂，而工厂要先有引擎。
    set_recorder(OperLogRecorder(DbSink(get_session_factory())))
    try:
        yield
    finally:
        # 先排空操作日志队列再关下面两个，顺序反了会丢掉最后一批。
        # 数据库放最后：日志改成落库之后，排空队列还要用它。
        await close_recorder()
        await close_redis_client()
        await close_engine()


app = FastAPI(
    title=settings.app_name,
    debug=settings.app_debug,
    version="0.1.0",
    lifespan=lifespan,
)

# 各模块的领域异常映射必须在注册处理器之前登记进去。
# 模块多起来之后，这几行会挪进 app/bootstrap/。
register_error_mappings(AUTH_ERROR_MAPPINGS)
register_error_mappings(CAPTCHA_ERROR_MAPPINGS)
register_error_mappings(ORDER_ERROR_MAPPINGS)
register_error_mappings(MAIL_ERROR_MAPPINGS)
register_error_mappings(USER_ERROR_MAPPINGS)
register_error_mappings(DEPT_ERROR_MAPPINGS)
register_error_mappings(TENANT_ERROR_MAPPINGS)
register_error_mappings(CLIENT_ERROR_MAPPINGS)
register_error_mappings(EMAIL_CODE_ERROR_MAPPINGS)
register_exception_handlers(app)
app.include_router(router, prefix=settings.api_prefix)
