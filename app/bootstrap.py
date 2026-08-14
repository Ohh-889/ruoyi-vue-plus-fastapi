"""组装根：进程级的一次性初始化，以及 FastAPI 实例的装配。

运行期资源（连接池、后台协程）的启停在 `app/lifecycle.py`，两者的生命周期不同，见那边的
模块说明。
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.error_mappings import all_error_mappings
from app.api.exception_handlers import register_exception_handlers
from app.api.middleware import (
    AccessLogMiddleware,
    BodySizeLimitMiddleware,
    RequestIdMiddleware,
)
from app.api.router import router
from app.api.sse import router as sse_router
from app.api.websocket import router as websocket_router
from app.config import get_settings
from app.core.exceptions import register_error_mappings
from app.core.logger import setup_logging
from app.lifecycle import lifespan
from app.modules.message.dependencies import register_message_handlers

APP_VERSION = "0.1.0"

_process_configured = False


def configure_process() -> None:
    """进程级的一次性初始化。重复调用是空操作。

    这几张表都挂在模块全局上，一个进程配一次就够，配第二次要么无意义要么直接抛
    （`register_message_handlers` 会撞 `DuplicateHandler`，那是故意的）。

    做成显式幂等，而不是靠"写在 import 期所以只跑一次"：后者让**代码放在哪一行**成了承重
    结构 —— 谁把它挪进 lifespan（测试里每个 TestClient 都会跑一遍）就会炸，而报错读不出
    真正的约束是什么。
    """
    global _process_configured
    if _process_configured:
        return

    # 要早于任何一行日志：配置之前打出来的走标准库默认配置，格式和级别都不对。
    # uvicorn 先于我们配好它自己那几个 logger，这里会接管掉。
    setup_logging(get_settings())

    # 各模块的领域异常映射必须在注册处理器之前登记进去，见 app/api/error_mappings.py。
    for mappings in all_error_mappings():
        register_error_mappings(mappings)

    # 上行命令的装配：谁认领哪种 type。
    register_message_handlers()

    _process_configured = True


def create_app() -> FastAPI:
    """装配一个 FastAPI 实例。

    做成工厂而不是只有模块级单例：哪些路由挂得上（WEBSOCKET_ENABLED / SSE_ENABLED）是装配期
    读配置决定的，单例意味着这些开关在第一次 import 时就冻住了，测试没法验另一半分支。

    注意 `get_settings` 带 lru_cache：想拿一个按新配置装配的 app，改完环境变量要先
    `get_settings.cache_clear()`，光调本函数拿到的还是同一份配置。
    """
    configure_process()
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        debug=settings.app_debug,
        version=APP_VERSION,
        lifespan=lifespan,
    )

    # add_middleware 是后加的包在外面，所以这几行的顺序和执行顺序相反。请求 id 那层放在业务
    # 中间件的最外面，之后再加的中间件不用关心自己排在哪，打出来的日志都带得上 id。
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_body_size)
    if settings.access_log_enabled:
        app.add_middleware(AccessLogMiddleware, slow_ms=settings.access_log_slow_ms)
    app.add_middleware(RequestIdMiddleware)

    # CORS 放在最外层（最后加）：里面任何一层提前返回 —— 体积超限的 413、异常处理器兜出来的
    # 500 —— 响应也带得上跨域头，否则浏览器只会报一个跨域错，真正的状态码前端看不见。
    # 这里不看环境、不读配置，一律放开；要收窄时把 allow_origins 换成来源列表即可。
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)

    app.include_router(router, prefix=settings.api_prefix)
    if settings.websocket_enabled:
        app.include_router(websocket_router)
    if settings.sse_enabled:
        app.include_router(sse_router)

    return app
