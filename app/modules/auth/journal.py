"""往登录日志里记一笔。

`logininfor` 模块负责怎么落库，这里负责两件它管不着的事：把 auth 自己的 `Caller` /
`AuthorizedClient` 拼成它要的 `LoginAttempt`，以及决定写失败了怎么办。

登录、登出、注册三条路都要记，各自的用例编排在不同的类里。把这两件事收在一处，是为了
"写日志失败不影响主流程"这条只有一个实现——散开写的话，早晚有一条路上的 try/except 漏掉。
"""

from __future__ import annotations

from dataclasses import dataclass

import structlog

from app.core.exceptions import public_message_for, resolve_error_mapping
from app.modules.client.service import AuthorizedClient
from app.modules.logininfor.constants import LoginStatus
from app.modules.logininfor.service import LoginAttempt, LoginInfoService

logger = structlog.get_logger(__name__)

# 写进登录日志 msg 列的固定文案。失败那条的文案来自异常映射表，见 failure_message。
LOGIN_SUCCESS_MESSAGE = "登录成功"
LOGOUT_MESSAGE = "退出成功"
REGISTER_MESSAGE = "注册成功"
UNKNOWN_FAILURE_MESSAGE = "登录失败"


@dataclass(frozen=True, slots=True)
class Caller:
    """这次请求是从哪儿来的。登录日志要记，其余流程用不到。

    在 `api/deps.py` 里从 Request 取，用例只认这个结构 —— 服务层不 import fastapi。
    """

    ip: str | None = None
    user_agent: str | None = None


# 用例的默认实参。定时任务、CLI 这类没有请求的调用方拿到的就是它，日志里那几列留空。
UNKNOWN_CALLER = Caller()


def failure_message(exc: Exception) -> str:
    """这次失败在日志里记成哪句话。

    记的就是发给用户的那一句，连"还可以再试 3 次""请 10 分钟后再试"这些动态部分一起 ——
    管理员在登录日志里看到的和用户当时看到的完全一样，对得上才好排查。没登记过的异常
    （也就是 bug）只记一句通用的：原始异常信息可能带着内网地址和 SQL，那些进应用日志，
    不进这张业务表。
    """
    mapping = resolve_error_mapping(exc)
    if mapping is None:
        return UNKNOWN_FAILURE_MESSAGE
    return public_message_for(exc, mapping)


class LoginJournal:
    def __init__(self, logs: LoginInfoService) -> None:
        self._logs = logs

    async def record(
        self,
        *,
        tenant_id: str,
        username: str,
        status: LoginStatus,
        message: str,
        caller: Caller,
        client: AuthorizedClient | None = None,
    ) -> None:
        """记一条登录日志。写不进去只告警，不影响调用方这次的结果。

        这是本项目允许吞异常的那一类：旁路逻辑不能反过来决定主流程。日志表写不进去时，
        让一个密码正确的用户登不进来是更坏的结果，而堆栈已经进了应用日志。
        """
        try:
            await self._logs.record(
                LoginAttempt(
                    tenant_id=tenant_id,
                    username=username,
                    status=status,
                    message=message,
                    ip=caller.ip,
                    user_agent=caller.user_agent,
                    client_key=client.client_key if client else None,
                    device_type=client.device_type if client else None,
                )
            )
        except Exception:
            logger.exception("登录日志写入失败", tenant_id=tenant_id, username=username)
