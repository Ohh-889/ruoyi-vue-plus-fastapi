import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.exception_handlers import register_exception_handlers
from app.api.ratelimit import RATE_LIMIT_ERROR_MAPPINGS
from app.api.router import router
from app.api.sse import router as sse_router
from app.api.websocket import router as websocket_router
from app.config import get_settings
from app.core.exceptions import register_error_mappings
from app.core.operlog import OperLogRecorder, close_recorder, set_recorder
from app.core.taskqueue import start_task_runners, stop_task_runners
from app.core.taskqueue.runtime import INSTANCE_ID as TASK_INSTANCE_ID
from app.infra.db import close_engine, get_engine, get_session_factory
from app.infra.db.scoping import install_audit_filling, install_tenant_scoping
from app.infra.mail import MAIL_ERROR_MAPPINGS, get_mailer
from app.infra.realtime import close_realtime, start_realtime
from app.infra.redis import close_redis_client, get_redis_client
from app.infra.sms import SMS_ERROR_MAPPINGS, get_sms_sender
from app.modules.auth.exceptions import AUTH_ERROR_MAPPINGS
from app.modules.captcha.exceptions import CAPTCHA_ERROR_MAPPINGS
from app.modules.client.exceptions import CLIENT_ERROR_MAPPINGS
from app.modules.config.exceptions import CONFIG_ERROR_MAPPINGS
from app.modules.dept.exceptions import DEPT_ERROR_MAPPINGS
from app.modules.dict.exceptions import DICT_ERROR_MAPPINGS
from app.modules.emailcode.exceptions import EMAIL_CODE_ERROR_MAPPINGS
from app.modules.logininfor.exceptions import LOGIN_INFO_ERROR_MAPPINGS
from app.modules.menu.exceptions import MENU_ERROR_MAPPINGS
from app.modules.message.dependencies import register_message_handlers
from app.modules.message.exceptions import MESSAGE_ERROR_MAPPINGS
from app.modules.notice.exceptions import NOTICE_ERROR_MAPPINGS
from app.modules.notification.exceptions import NOTIFICATION_ERROR_MAPPINGS
from app.modules.notification.snowflake import start_snowflake, stop_snowflake
from app.modules.operlog.exceptions import OPER_LOG_ERROR_MAPPINGS
from app.modules.operlog.sink import DbSink
from app.modules.order.api.errors import ORDER_ERROR_MAPPINGS
from app.modules.permission.exceptions import PERMISSION_ERROR_MAPPINGS
from app.modules.post.exceptions import POST_ERROR_MAPPINGS
from app.modules.role.exceptions import ROLE_ERROR_MAPPINGS
from app.modules.smscode.exceptions import SMS_CODE_ERROR_MAPPINGS
from app.modules.tenant.exceptions import TENANT_ERROR_MAPPINGS
from app.modules.user.exceptions import USER_ERROR_MAPPINGS

settings = get_settings()

# Uvicorn 默认只配置 uvicorn.* logger，app.* 会继承根 logger 的 WARNING，导致业务日志全部
# 被过滤。根 logger 保持 WARNING 避免第三方库刷屏，只单独开本项目这一档（LOG_LEVEL）。
#
# 根 logger 的 WARNING 不会挡住 app 的 DEBUG：过滤发生在产生记录的那个 logger 上，之后只看
# handler 的级别，祖先 logger 的级别不再参与判断。
logging.basicConfig(level=logging.WARNING)
logging.getLogger("app").setLevel(settings.log_level)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    redis = get_redis_client()  # 提前建好连接池，配置有问题在启动时就暴露
    get_mailer()  # 同理：TLS 开关冲突这类配置错，要在启动时炸而不是等第一封信
    get_sms_sender()  # 同理：认不出的 SMS_PROVIDER 要在启动时炸而不是等第一条验证码
    # 只能暴露连接串本身的语法错误：建引擎不连接，连不上要等第一条 SQL
    get_engine()
    # ORM 的自动拼接。审计列什么部署都要填；租户条件只有多租户部署才补，单租户装了也是
    # 每条语句多补一个恒真的 tenant_id = '000000'。
    install_audit_filling()
    if settings.tenant_enabled:
        install_tenant_scoping()
    # 操作日志落库。放在这里而不是 import 期：sink 要拿会话工厂，而工厂要先有引擎。
    set_recorder(OperLogRecorder(DbSink(get_session_factory())))
    await start_realtime(redis)
    if settings.notify_enabled:
        # 雪花要排在 relay 之前：relay 派发的任务会发号，没有发号器会直接抛。
        # 这一步会真的连 Redis（租机器号），所以跟着 NOTIFY_ENABLED 走。
        await start_snowflake(redis, instance_id=TASK_INSTANCE_ID)
    await start_task_runners(get_session_factory())
    try:
        yield
    finally:
        # 顺序：先停 relay（它要用数据库），再排空操作日志，再停实时推送（订阅还在用
        # Redis），最后关 Redis 和数据库。反了的话协程会在已经关掉的连接上醒来。
        await stop_task_runners()
        await stop_snowflake()
        await close_recorder()
        await close_realtime()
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
register_error_mappings(CONFIG_ERROR_MAPPINGS)
register_error_mappings(DICT_ERROR_MAPPINGS)
register_error_mappings(MENU_ERROR_MAPPINGS)
register_error_mappings(NOTICE_ERROR_MAPPINGS)
register_error_mappings(NOTIFICATION_ERROR_MAPPINGS)
register_error_mappings(LOGIN_INFO_ERROR_MAPPINGS)
register_error_mappings(OPER_LOG_ERROR_MAPPINGS)
register_error_mappings(POST_ERROR_MAPPINGS)
register_error_mappings(ROLE_ERROR_MAPPINGS)
register_error_mappings(PERMISSION_ERROR_MAPPINGS)
register_error_mappings(TENANT_ERROR_MAPPINGS)
register_error_mappings(CLIENT_ERROR_MAPPINGS)
register_error_mappings(EMAIL_CODE_ERROR_MAPPINGS)
register_error_mappings(SMS_ERROR_MAPPINGS)
register_error_mappings(SMS_CODE_ERROR_MAPPINGS)
register_error_mappings(RATE_LIMIT_ERROR_MAPPINGS)
register_error_mappings(MESSAGE_ERROR_MAPPINGS)
register_exception_handlers(app)

# 上行命令的装配：谁认领哪种 type。
#
# 和上面的异常映射一样放在 import 期而不是 lifespan：这两张表都是进程级的，而 lifespan
# 在测试里会随每个 TestClient 跑一遍，重复登记会撞上 DuplicateHandler。
register_message_handlers()


app.include_router(router, prefix=settings.api_prefix)
if settings.websocket_enabled:
    app.include_router(websocket_router)
if settings.sse_enabled:
    app.include_router(sse_router)
