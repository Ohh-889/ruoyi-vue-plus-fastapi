"""一份短信通道配置：走哪家、用什么身份发、每个号码一天最多发几条。

字段名沿用 sms4j / RuoYi `sms.blends` 那份 yml（`access-key-id` / `access-key-secret` /
`sdk-app-id` / `signature`），从 RuoYi 迁过来的配置照着填，不用查对照表。腾讯云控制台把
前两个叫 SecretId / SecretKey，是同一对东西。

只支持一套账号。多套要么把 .env 里塞一行 JSON，要么给整个 Settings 开嵌套分隔符，而目前
没有哪个调用方需要第二套。真到了各租户各配一套那天，照搬 `app/infra/oss/factory.py`：
这个类是 frozen 的，可以直接拿来当客户端缓存的 key。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.config import Settings
from app.infra.sms.exceptions import SmsConfigError

# 支持的通道。取值沿用 sms4j 的 supplier 命名，接阿里云时这里加 "alibaba"。
Provider = Literal["log", "tencent"]


@dataclass(frozen=True, slots=True)
class SmsConfig:
    """短信通道的选择和账号级配置。

    frozen 让它可以被多个协程共享而不用担心谁改了谁。
    """

    # log：把短信写进日志，不往外发。默认值就是它，理由见 LogTransport。
    provider: Provider = "log"
    # 短信签名，国内每条短信都必须带一个已报备的签名，如"某某科技"。对应 sms4j 的 signature。
    sign_name: str = ""
    enabled: bool = True

    # 服务商凭据。log 通道用不上，所以默认全空。
    access_key_id: str = ""
    access_key_secret: str = ""
    # 腾讯云独有，形如 1400006666。别家留空。
    sdk_app_id: str = ""
    # 腾讯云的地域，留空由 transport 给默认值。
    region: str = ""

    # 单个手机号一天最多发几条，0 表示不限。对应 sms4j 的 account-max（RuoYi 配 30）。
    #
    # 默认 0 而配置项默认 30，不是笔误：这是个纯值对象，不该假设进程里有 redis 可用。
    # 真实部署的值由 SMS_DAILY_MAX_PER_PHONE 给，见 from_settings。
    daily_max_per_phone: int = 0

    def __post_init__(self) -> None:
        """凭据缺失在构造时就报出来，而不是拖到第一条验证码才暴露。

        `app/lifecycle.py` 在 lifespan 里建了一次全局 SmsSender，所以配错的后果是启动失败，
        不是上线之后用户收不到码。
        """
        if not self.enabled or self.provider == "log":
            # log 通道不需要任何凭据，关掉时也不该让应用起不来
            return

        missing = [
            name
            for name, value in (
                ("SMS_ACCESS_KEY_ID", self.access_key_id),
                ("SMS_ACCESS_KEY_SECRET", self.access_key_secret),
                ("SMS_SIGN_NAME", self.sign_name),
            )
            if not value
        ]
        if self.provider == "tencent" and not self.sdk_app_id:
            missing.append("SMS_SDK_APP_ID")
        if missing:
            raise SmsConfigError(f"SMS_PROVIDER={self.provider} 还缺这些配置：{'、'.join(missing)}")

    @classmethod
    def from_settings(cls, settings: Settings) -> SmsConfig:
        """从应用配置构造。

        本模块只在这一处认识 Settings，其余代码一律传 SmsConfig，于是测试和将来按租户配号
        的场景都能自己造配置，不用去改全局设置。
        """
        return cls(
            provider=settings.sms_provider,
            sign_name=settings.sms_sign_name,
            enabled=settings.sms_enabled,
            access_key_id=settings.sms_access_key_id,
            access_key_secret=settings.sms_access_key_secret,
            sdk_app_id=settings.sms_sdk_app_id,
            region=settings.sms_region,
            daily_max_per_phone=settings.sms_daily_max_per_phone,
        )
