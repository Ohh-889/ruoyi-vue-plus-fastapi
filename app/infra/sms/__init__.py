"""短信设施：发送流程本身，以及它下面可换的通道。

    client.py      发送流程 + 通道选择 + LogTransport + 号码脱敏 + 全局单例
    exceptions.py  三类短信异常和它们对外的 HTTP 表现

**没有短信服务商也能把手机验证码登录跑通**：默认的 `LogTransport` 把验证码写进日志，
发码、存码、验码、发令牌整条路径都是真的，只有最后一跳没出机器。拿到签名和模板号之后，
新增一个实现 `SmsTransport` 的模块、在 `_build_transport` 里加一个分支就切过去了，
`app/modules/smscode/` 和 `app/modules/auth/` 一行不用改。

用法：

    from app.infra.sms import get_sms_sender

    receipt = await get_sms_sender().send(
        to="13800138000",
        template_id="SMS_123456",
        params={"code": "123456"},
    )

已知缺口：不做失败重试，不查发送状态回执，不支持群发。
"""

from app.infra.sms.client import (
    LogTransport,
    SmsConfig,
    SmsMessage,
    SmsSender,
    SmsTransport,
    get_sms_sender,
    mask_phone,
    set_sms_sender,
)
from app.infra.sms.exceptions import (
    SMS_ERROR_MAPPINGS,
    SmsConfigError,
    SmsDeliveryError,
    SmsError,
    SmsMessageError,
)

__all__ = [
    "SMS_ERROR_MAPPINGS",
    "LogTransport",
    "SmsConfig",
    "SmsConfigError",
    "SmsDeliveryError",
    "SmsError",
    "SmsMessage",
    "SmsMessageError",
    "SmsSender",
    "SmsTransport",
    "get_sms_sender",
    "mask_phone",
    "set_sms_sender",
]
