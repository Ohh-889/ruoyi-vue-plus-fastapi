"""发短信：拼一条短信、交给通道、记一条查得回来的日志。

SmsSender 负责一次发送的流程，真正碰服务商的是 transport。拆成两块是为了让"还没有短信
服务商"成为一个正常状态而不是缺口：`LogTransport` 把验证码写进日志，登录流程从发码到验码
全程跑得通，等签名和模板号批下来只新增一个 transport 文件，业务侧一行不改。

短信按模板计费也按模板报备，所以 send 收的是模板号加变量，不是一整段文本。签名是账号级
的，跟着配置走，不用每次传。接 Twilio 这类自由文本服务商时，由那个 transport 自己拿
params 渲染成正文。

配置从构造参数进来而不是在方法里读全局 settings，于是测试可以直接塞假配置；将来要按租户
用不同的服务商账号，每个租户建一个 SmsSender 就行，这里一行不用改。
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal, Protocol, runtime_checkable

import structlog

from app.config import Settings, get_settings
from app.infra.sms.exceptions import SmsConfigError, SmsMessageError

logger = structlog.get_logger(__name__)

# 国内手机号的长度。只挡明显的手误，真正判定号码通不通的是那条短信发不发得出去。
_PHONE_LENGTH = 11


@dataclass(frozen=True, slots=True)
class SmsConfig:
    """短信通道的选择和账号级配置。

    frozen 让它可以被多个协程共享而不用担心谁改了谁。
    """

    # log：把短信写进日志，不往外发。默认值就是它，理由见 LogTransport。
    provider: Literal["log"] = "log"
    # 短信签名，国内每条短信都必须带一个已报备的签名，如"某某科技"。
    sign_name: str = ""
    enabled: bool = True


@dataclass(frozen=True, slots=True)
class SmsMessage:
    """一条待发的短信。

    正文不在这里：模板号和变量交给服务商拼，这是国内短信的固有形状。
    """

    phone: str
    template_id: str
    params: Mapping[str, str] = field(default_factory=dict)
    sign_name: str = ""


@runtime_checkable
class SmsTransport(Protocol):
    """把一条短信送出去，返回服务商给的回执号。

    接真实服务商就是实现它：新建 `app/infra/sms/aliyun.py` 之类的模块，把服务商的错误码
    翻译成 `SmsDeliveryError`（可重试）/ `SmsMessageError`（内容不对）/ `SmsConfigError`
    （配置不对），再到 `_build_transport` 加一个分支。
    """

    async def send(self, message: SmsMessage) -> str: ...


class LogTransport:
    """把短信写进日志，不真发。没有短信服务商时的默认通道。

    **验证码是明文写进日志的**，这条通道只能用在开发和自动化测试里。生产环境把
    SMS_PROVIDER 换成真实服务商，否则任何拿得到日志的人都能登录任何账号。用 warning 级别
    正是为了让它在生产的日志里刺眼。

    不做静默丢弃：什么都不打印的话，开发时会以为"发出去了只是没收到"，而实际上从来没发过。
    """

    def __init__(self, config: SmsConfig) -> None:
        self._config = config

    async def send(self, message: SmsMessage) -> str:
        receipt = uuid.uuid4().hex
        logger.warning(
            "短信未真实发送（SMS_PROVIDER=log）",
            receipt=receipt,
            phone=message.phone,
            sign_name=message.sign_name,
            template_id=message.template_id,
            params=dict(message.params),
        )
        return receipt


class SmsSender:
    """发短信的入口。"""

    def __init__(self, config: SmsConfig, *, transport: SmsTransport | None = None) -> None:
        self._config = config
        self._transport = transport or _build_transport(config)

    async def send(self, *, to: str, template_id: str, params: Mapping[str, str]) -> str:
        """发一条短信，返回服务商给的回执号。

        调用方应该把返回值记进自己的业务日志。用户报"没收到"时，凭它能在本模块的日志和
        服务商的发送记录里查到同一条，否则只剩时间戳和手机号可以对，对不准。
        """
        if not self._config.enabled:
            raise SmsConfigError("短信服务未启用，请打开 SMS_ENABLED")

        phone = to.strip()
        if not phone.isdigit() or len(phone) != _PHONE_LENGTH:
            # 号码不进异常消息：它会进日志，而日志的可见范围远大于这次请求
            raise SmsMessageError("手机号格式不合法")

        message = SmsMessage(
            phone=phone,
            template_id=template_id,
            params=params,
            sign_name=self._config.sign_name,
        )

        started = time.perf_counter()
        try:
            receipt = await self._transport.send(message)
        except Exception as exc:
            # 手机号脱敏，模板变量整个不进日志：验证码就在里面
            logger.warning(
                "短信发送失败",
                provider=self._config.provider,
                phone=mask_phone(phone),
                template_id=template_id,
                elapsed_ms=_elapsed_ms(started),
                reason=str(exc),
            )
            raise

        logger.info(
            "短信已发送",
            receipt=receipt,
            provider=self._config.provider,
            phone=mask_phone(phone),
            template_id=template_id,
            elapsed_ms=_elapsed_ms(started),
        )
        return receipt


def mask_phone(phone: str) -> str:
    """把中间四位盖掉。短于 7 位的按整串盖，别把一个短号原样打出去。"""
    if len(phone) < 7:
        return "*" * len(phone)
    return f"{phone[:3]}****{phone[-4:]}"


def _build_transport(config: SmsConfig) -> SmsTransport:
    """按配置挑一条通道。认不出的 provider 直接抛，不回落到 log。

    悄悄回落等于生产环境以为在发短信，实际上只在往日志里写验证码。
    """
    match config.provider:
        case "log":
            return LogTransport(config)
        case unknown:
            raise SmsConfigError(f"不认识的 SMS_PROVIDER：{unknown}")


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _config_from_settings(settings: Settings) -> SmsConfig:
    return SmsConfig(
        provider=settings.sms_provider,
        sign_name=settings.sms_sign_name,
        enabled=settings.sms_enabled,
    )


# --- 全局单例 ---------------------------------------------------------------
# 定时任务、CLI、消息消费者拿不到 Request，需要一条不依赖请求上下文的入口。
# 惰性创建，让测试能在第一次使用前换掉它，也避免 import 阶段就读配置。
# 没有 close_sms_sender：log 通道不持有任何连接。接了要复用 HTTP 连接的服务商 SDK 时
# 要补一个，并挂进 lifespan。

_sender: SmsSender | None = None


def get_sms_sender() -> SmsSender:
    global _sender
    if _sender is None:
        _sender = SmsSender(_config_from_settings(get_settings()))
    return _sender


def set_sms_sender(sender: SmsSender | None) -> None:
    """测试用：替换单例。传 None 表示重置。"""
    global _sender
    _sender = sender
