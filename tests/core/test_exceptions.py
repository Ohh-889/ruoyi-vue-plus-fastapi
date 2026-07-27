import pytest
from redis.exceptions import (
    AuthenticationError,
    BusyLoadingError,
    DataError,
    LockError,
    LockNotOwnedError,
    RedisError,
    ResponseError,
)
from redis.exceptions import (
    ConnectionError as RedisConnectionError,
)
from redis.exceptions import (
    TimeoutError as RedisTimeoutError,
)

from app.core.exceptions import (
    DEFAULT_STATUS_CODE,
    ERROR_MAPPINGS,
    ErrorMapping,
    resolve_error_mapping,
    status_code_for,
)


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (LockError("抢锁失败"), 503),
        (LockNotOwnedError("锁已易主"), 503),
        (RedisConnectionError("连不上"), 503),
        (AuthenticationError("密码错了"), 503),
        (BusyLoadingError("正在加载 RDB"), 503),
        (RedisTimeoutError("超时"), 503),
        (ResponseError("WRONGTYPE"), 500),
        (DataError("类型不对"), 500),
        (RedisError("其他"), 500),
    ],
)
def test_known_exceptions_map_to_a_status_code(exc: Exception, expected: int) -> None:
    assert status_code_for(exc) == expected


def test_subclass_resolves_to_the_most_specific_mapping() -> None:
    """LockNotOwnedError 同时是 LockError 和 RedisError，必须命中前者。"""
    mapping = resolve_error_mapping(LockNotOwnedError("锁已易主"))

    assert mapping is ERROR_MAPPINGS[LockError]


def test_unmapped_exception_has_no_mapping() -> None:
    assert resolve_error_mapping(ValueError("随便")) is None


def test_unmapped_exception_falls_back_to_500() -> None:
    assert status_code_for(ValueError("随便")) == DEFAULT_STATUS_CODE


def test_retryable_failures_carry_a_retry_hint() -> None:
    assert ERROR_MAPPINGS[LockError].retry_after is not None
    assert ERROR_MAPPINGS[RedisConnectionError].retry_after is not None


def test_non_retryable_failures_carry_no_retry_hint() -> None:
    """500 是代码问题，让客户端重试只会放大压力。"""
    assert ERROR_MAPPINGS[RedisError].retry_after is None


def test_business_code_defaults_to_the_status_code() -> None:
    """绝大多数错误不需要单独的业务码，别逼着每条映射都编一个。"""
    assert ErrorMapping(404, "订单不存在").business_code == "404"


def test_business_code_can_be_overridden_for_frontend_flows() -> None:
    """令牌过期要触发前端自动续签，这是 401 表达不了的（"续签能过"还是"必须重登"）。"""
    assert ErrorMapping(401, "登录已过期", code="9999").business_code == "9999"


@pytest.mark.parametrize("mapping", ERROR_MAPPINGS.values(), ids=lambda m: str(m.status_code))
def test_public_messages_never_leak_internals(mapping: object) -> None:
    """对外文案必须是固定句子，不能带地址、端口、异常类名。"""
    message = mapping.message  # type: ignore[attr-defined]

    assert "redis" not in message.lower()
    assert "Error" not in message
    assert ":" not in message
