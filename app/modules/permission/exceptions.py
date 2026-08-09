"""授权失败的异常，以及它对外表现成什么 HTTP。

只有一个异常类。权限点不够和角色不够对客户端是同一件事——都是"你不能做这个"，都回 403、
都是同一句话；分成两个类只会让映射表多一行而调用方永远不需要区分。要区分的是排查的人，
所以缺了什么写进异常自己的消息，进日志不进响应。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class PermissionDenied(Exception):
    """当前账号不满足这个接口声明的授权要求。"""

    def __init__(self, required: tuple[str, ...], *, kind: str) -> None:
        super().__init__(f"缺少{kind}：{'、'.join(required)}")
        self.required = required
        self.kind = kind


# 由 app/main.py 在启动时登记进全局映射表。
PERMISSION_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 不给业务码：前端拿到它只是弹个 msg，不走特殊流程。
    #
    # 文案不说缺哪一条权限。说了等于给外部提供一个枚举系统内部权限点的接口，和用户名冲突
    # 那条不说"该账号已注册"是同一条理由。缺什么在异常自己的消息里，只进日志。
    PermissionDenied: ErrorMapping(HTTPStatus.FORBIDDEN, "没有权限执行该操作"),
}
