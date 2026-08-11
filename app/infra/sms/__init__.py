"""短信设施：发送流程本身，以及它下面可换的通道。

    config.py      一份通道配置：走哪家、用什么身份、单号日限多少
    message.py     一条待发短信，以及 SmsTransport 端口
    client.py      发送流程 + 通道选择 + LogTransport + 号码脱敏 + 全局单例
    quota.py       单号当日额度，对应 sms4j 的 account-max
    tencent.py     腾讯云通道
    exceptions.py  四类短信异常和它们对外的 HTTP 表现

**没有短信服务商也能把手机验证码登录跑通**：默认的 `LogTransport` 把验证码写进日志，
发码、存码、验码、发令牌整条路径都是真的，只有最后一跳没出机器。

换服务商是改 `SMS_PROVIDER`，业务侧一行不用动。接新的一家是新增一个实现 `SmsTransport`
的模块、在 `_build_transport` 里加一个分支，`app/modules/smscode/` 和 `app/modules/auth/`
同样不用改。

用法：

    from app.infra.sms import get_sms_sender

    receipt = await get_sms_sender().send(
        to="13800138000",
        template_id="SMS_123456",
        params={"code": "123456"},
    )

已知缺口：不做失败重试，不查发送状态回执，不支持群发，只能配一套服务商账号（多套的做法
见 config.py）。防滥用只有单号维度——单号冷却在 `app/modules/smscode/`，单号日限在
`quota.py`，两者都挡不住换一批号码轮着发。
"""

from app.infra.sms.client import (
    LogTransport,
    SmsSender,
    close_sms_sender,
    get_sms_sender,
    mask_phone,
    set_sms_sender,
)
from app.infra.sms.config import Provider, SmsConfig
from app.infra.sms.exceptions import (
    SMS_ERROR_MAPPINGS,
    SmsConfigError,
    SmsDeliveryError,
    SmsError,
    SmsMessageError,
    SmsQuotaExceeded,
)
from app.infra.sms.message import SmsMessage, SmsTransport
from app.infra.sms.quota import DailyQuota
from app.infra.sms.tencent import TencentTransport

__all__ = [
    "SMS_ERROR_MAPPINGS",
    "DailyQuota",
    "LogTransport",
    "Provider",
    "SmsConfig",
    "SmsConfigError",
    "SmsDeliveryError",
    "SmsError",
    "SmsMessage",
    "SmsMessageError",
    "SmsQuotaExceeded",
    "SmsSender",
    "SmsTransport",
    "TencentTransport",
    "close_sms_sender",
    "get_sms_sender",
    "mask_phone",
    "set_sms_sender",
]
