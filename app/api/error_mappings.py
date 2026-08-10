"""领域异常 → HTTP 响应映射的汇总。

`app/core/exceptions.py` 定表的结构，内容分两处来：业务模块在自己的 `manifest.py` 里声明，
横切设施没有模块可挂，列在下面这张表里。`app/bootstrap.py` 在进程初始化时统一登记。

漏登记的症状很难查：那个异常会掉进兜底分支按 500 返回，而模块自己的测试全绿 —— 它们直接
断言异常类型，根本不经过 HTTP。业务模块那一半已经交给自动发现，剩下这张手写的表由
`tests/api/test_manifests.py` 守着。
"""

from __future__ import annotations

from collections.abc import Mapping

from app.api.manifests import all_manifests
from app.api.ratelimit import RATE_LIMIT_ERROR_MAPPINGS
from app.core.exceptions import ErrorMapping
from app.infra.mail import MAIL_ERROR_MAPPINGS
from app.infra.oss import OSS_ERROR_MAPPINGS
from app.infra.sms import SMS_ERROR_MAPPINGS

# 横切设施的映射：不属于任何业务模块，但一样要有面向调用方的状态码和文案。
INFRA_ERROR_MAPPINGS: tuple[Mapping[type[Exception], ErrorMapping], ...] = (
    RATE_LIMIT_ERROR_MAPPINGS,
    MAIL_ERROR_MAPPINGS,
    SMS_ERROR_MAPPINGS,
    OSS_ERROR_MAPPINGS,
)


def all_error_mappings() -> tuple[Mapping[type[Exception], ErrorMapping], ...]:
    """横切设施的，加上各模块 manifest 声明的。

    顺序不影响行为：`register_error_mappings` 对同一个异常类重复登记不同映射会直接抛错，
    不是后者覆盖前者。
    """
    return INFRA_ERROR_MAPPINGS + tuple(
        manifest.error_mappings
        for manifest in all_manifests()
        if manifest.error_mappings is not None
    )


__all__ = ["INFRA_ERROR_MAPPINGS", "all_error_mappings"]
