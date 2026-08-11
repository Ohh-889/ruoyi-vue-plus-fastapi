"""发短信：拼一条短信、扣一条额度、交给通道、记一条查得回来的日志。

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

import structlog

from app.config import get_settings
from app.infra.sms.config import SmsConfig
from app.infra.sms.exceptions import SmsConfigError, SmsMessageError
from app.infra.sms.message import SmsMessage, SmsTransport
from app.infra.sms.quota import DailyQuota
from app.infra.sms.tencent import TencentTransport

logger = structlog.get_logger(__name__)

# 国内手机号的长度。只挡明显的手误，真正判定号码通不通的是那条短信发不发得出去。
_PHONE_LENGTH = 11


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

    def __init__(
        self,
        config: SmsConfig,
        *,
        transport: SmsTransport | None = None,
        quota: DailyQuota | None = None,
    ) -> None:
        self._config = config
        self._transport = transport or _build_transport(config)
        self._quota = quota or _build_quota(config)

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
            # 扣额度和发送共用下面那条失败日志：超限也是一次"没发出去"，运维要在同一处看到
            if self._quota is not None:
                await self._quota.take(phone)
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

    async def aclose(self) -> None:
        """关掉通道持有的连接。

        用 getattr 找而不是写进 SmsTransport 协议：只有真连服务商的通道有连接要关，
        为此逼每个 transport 都写一个空方法不划算。
        """
        aclose = getattr(self._transport, "aclose", None)
        if aclose is not None:
            await aclose()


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
        case "tencent":
            return TencentTransport(config)
        case unknown:
            raise SmsConfigError(f"不认识的 SMS_PROVIDER：{unknown}")


def _build_quota(config: SmsConfig) -> DailyQuota | None:
    """配了单号日限就建一个计数器，没配就返回 None。

    None 而不是一个"上限无穷大"的计数器：后者每发一条都要走一次 redis，只为得到一个
    永远为真的结论。
    """
    if config.daily_max_per_phone <= 0:
        return None
    return DailyQuota(config.daily_max_per_phone)


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


# --- 全局单例 ---------------------------------------------------------------
# 定时任务、CLI、消息消费者拿不到 Request，需要一条不依赖请求上下文的入口。
# 惰性创建，让测试能在第一次使用前换掉它，也避免 import 阶段就读配置。

_sender: SmsSender | None = None


def get_sms_sender() -> SmsSender:
    global _sender
    if _sender is None:
        _sender = SmsSender(SmsConfig.from_settings(get_settings()))
    return _sender


def set_sms_sender(sender: SmsSender | None) -> None:
    """测试用：替换单例。传 None 表示重置。"""
    global _sender
    _sender = sender


async def close_sms_sender() -> None:
    """关掉单例持有的连接。在 lifespan 里调。"""
    global _sender
    if _sender is not None:
        await _sender.aclose()
        _sender = None
