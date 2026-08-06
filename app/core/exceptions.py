"""异常到 HTTP 语义的映射表。

放在 core 是因为操作日志也要用这张表记录接口真实返回的状态码。映射只存在于 api 的异常
处理器里的话，operlog 只能把所有非 HTTPException 一律记成 500，审计日志的状态码就和客户端
收到的对不上。依赖方向也只允许这样，core 不能 import api。

这里只产出状态码和对外文案，不构造 Response，那是 api 层的事。

对外文案一律是固定的通用句子，不带原始异常信息。redis 的报错会带上内网地址和端口
（实测 `Error ... connecting to localhost:6399.`），泄漏出去等于免费提供内网拓扑。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from http import HTTPStatus

from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import LockError, RedisError
from redis.exceptions import TimeoutError as RedisTimeoutError

from app.core.crypto.envelope import EncryptedPayloadRequired, MalformedEncryptedPayload
from app.core.excel.exceptions import ExcelFileTooLarge, ExcelFormatError, ExcelTooManyRows

DEFAULT_STATUS_CODE = HTTPStatus.INTERNAL_SERVER_ERROR


@dataclass(frozen=True, slots=True)
class ErrorMapping:
    """一类异常对外表现成什么样。"""

    # 传 http.HTTPStatus 常量而不是字面量。它是 int 子类，str() 出来仍然是 "409"，
    # business_code 和 JSONResponse 都照常工作。这依赖 Python 3.11+，更老的版本
    # str(HTTPStatus.CONFLICT) 会得到 "HTTPStatus.CONFLICT" 并被原样写进响应体。
    status_code: int
    # 返回给客户端的文案，必须是与具体异常无关的通用句子
    message: str
    # 告诉客户端多久后可以重试（秒），None 表示不下发 Retry-After。
    # 这里只填一类异常共用的固定值。每次请求算出来的秒数（冷却期还剩多久、限流窗口还剩多久）
    # 挂在异常实例上，见 retry_after_for。
    retry_after: int | None = None
    # 响应信封里的业务码。None 表示用 HTTP 状态码的字符串形式，绝大多数情况都够用。
    # 只有前端要按码走特殊流程时才显式指定：一个 401 分不出"续签一下就能过"和"必须重新
    # 登录"，而前端 skyroc-admin 的 VITE_SERVICE_EXPIRED_TOKEN_CODES / LOGOUT_CODES
    # 要按这个分支。
    code: str | None = None

    @property
    def business_code(self) -> str:
        """最终写进响应体 `code` 字段的值。"""
        return self.code if self.code is not None else str(self.status_code)


ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 抢锁失败说明同一资源正在被别的请求处理，是可重试的瞬时状态，不是服务端故障
    LockError: ErrorMapping(
        HTTPStatus.SERVICE_UNAVAILABLE, "业务处理中，请稍后再试", retry_after=1
    ),
    # AuthenticationError / BusyLoadingError 都是 ConnectionError 的子类，一并落到这里
    RedisConnectionError: ErrorMapping(
        HTTPStatus.SERVICE_UNAVAILABLE, "服务暂时不可用，请稍后再试", retry_after=5
    ),
    RedisTimeoutError: ErrorMapping(
        HTTPStatus.SERVICE_UNAVAILABLE, "服务暂时不可用，请稍后再试", retry_after=5
    ),
    # 兜底：ResponseError / DataError 这类多半是代码写错了（类型不匹配、参数非法），
    # 重试也没用，所以是 500 而不是 503
    RedisError: ErrorMapping(HTTPStatus.INTERNAL_SERVER_ERROR, "服务内部错误"),
    # 用 BAD_REQUEST 而不是 RuoYi 的 403：调用方没有权限问题，是这次请求不符合接口的传输
    # 约定。回 403 会让排查的人先去翻权限配置。
    EncryptedPayloadRequired: ErrorMapping(HTTPStatus.BAD_REQUEST, "该接口要求加密传输"),
    # 不区分是密钥解不开还是 GCM 校验没过，那属于服务端的算法细节
    MalformedEncryptedPayload: ErrorMapping(HTTPStatus.BAD_REQUEST, "请求内容解密失败"),
    # 传错文件、缺列、格式不对都是调用方能改的，文案由异常自己拼（缺哪几列要说出来）
    ExcelFormatError: ErrorMapping(HTTPStatus.BAD_REQUEST, "文件无法解析"),
    # 用 413 而不是 400：这是"东西太大"，网关和 APM 按这个码统计才对得上
    ExcelTooManyRows: ErrorMapping(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "数据行数超过上限"),
    ExcelFileTooLarge: ErrorMapping(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "文件大小超过上限"),
}


def register_error_mappings(mappings: Mapping[type[Exception], ErrorMapping]) -> None:
    """业务模块把自己的领域异常登记进来，由 app/main.py 在启动时调用。

    领域异常不能自带 HTTP 状态码，而 core 又不能反过来 import app.modules，
    所以表的结构留在 core，内容由外层填。

    重复登记同一个异常类会直接抛错，不静默覆盖。两个模块给同一个异常配了不同状态码时，
    生效的那个取决于 import 顺序，这种 bug 查起来能耗掉一天。
    """
    for exc_type, mapping in mappings.items():
        existing = ERROR_MAPPINGS.get(exc_type)
        if existing is not None and existing != mapping:
            raise ValueError(f"{exc_type.__name__} 已经登记过不同的映射：{existing} vs {mapping}")
    ERROR_MAPPINGS.update(mappings)


def resolve_error_mapping(exc: Exception) -> ErrorMapping | None:
    """按 MRO 找最具体的映射，没登记过返回 None。

    用 MRO 而不是按顺序 isinstance，是为了和 starlette 挑异常处理器的算法
    （_lookup_exception_handler）保持一致，这样 operlog 记的状态码和客户端收到的才一定相同。
    换成 isinstance 遍历，表的顺序一改两边就会悄悄分叉。
    """
    for cls in type(exc).__mro__:
        mapping = ERROR_MAPPINGS.get(cls)
        if mapping is not None:
            return mapping
    return None


# 异常想自己写一句对外文案时挂在这个属性上。
PUBLIC_MESSAGE_ATTR = "public_message"


def public_message_for(exc: Exception, mapping: ErrorMapping) -> str:
    """这个异常对外说哪句话。默认是映射表里那句固定的。

    留这个口子是因为有些话必须带一个数字才有用："还可以再试 3 次"、"请 10 分钟后再试"，
    静态表里写不出来。写进 `public_message` 的必须是我们自己拼的句子，**不能是 str(exc)**：
    原始异常带着内网地址、SQL 和账号名，这也正是这张表默认只给固定文案的原因。
    """
    override = getattr(exc, PUBLIC_MESSAGE_ATTR, None)
    return override if isinstance(override, str) and override else mapping.message


# 异常想自己算重试秒数时挂在这个属性上。
RETRY_AFTER_ATTR = "retry_after_seconds"


def retry_after_for(exc: Exception, mapping: ErrorMapping) -> int | None:
    """这个异常要不要下发 Retry-After，下发几秒。None 表示不下发。

    映射表是静态的，一类异常只能配一个固定值，"服务暂时不可用，5 秒后再试"这种够用。
    冷却期和限流不够用：还要等多久取决于这次请求打在窗口的哪个位置，而且窗口长度本身是
    配置项，写死在表里迟早和实际配置对不上。这类异常自己算好秒数挂在实例上。
    """
    override = getattr(exc, RETRY_AFTER_ATTR, None)
    if isinstance(override, int) and override >= 0:
        return override
    return mapping.retry_after


def status_code_for(exc: Exception) -> int:
    """异常最终对应的 HTTP 状态码，未登记的按 500 算。"""
    mapping = resolve_error_mapping(exc)
    return mapping.status_code if mapping is not None else DEFAULT_STATUS_CODE
