"""一条待发的短信，以及"把它送出去"这个端口。

单独一个文件是为了让各家服务商的 transport 只依赖它，不依赖 `client.py` —— 后者要 import
每一个 transport 去挑通道，反过来就成环了。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class SmsMessage:
    """一条待发的短信。

    正文不在这里：模板号和变量交给服务商拼，这是国内短信的固有形状。
    """

    phone: str
    template_id: str
    # 模板变量。**插入顺序必须和模板里 `{1} {2}` 的顺序一致**：阿里云按变量名填，腾讯云
    # 只收一个有序数组，名字在那边根本不传。两家共用这一个字段，代价就是顺序成了约定。
    params: Mapping[str, str] = field(default_factory=dict)
    sign_name: str = ""


@runtime_checkable
class SmsTransport(Protocol):
    """把一条短信送出去，返回服务商给的回执号。

    接新服务商就是实现它：新建 `app/infra/sms/aliyun.py` 之类的模块，把服务商的错误码
    翻译成 `SmsConfigError`（配置不对）/ `SmsMessageError`（内容不对）/ `SmsQuotaExceeded`
    （这个号今天发满了）/ `SmsDeliveryError`（可重试），再到 `client.py` 的
    `_build_transport` 加一个分支。

    持有连接的实现再加一个 `async def aclose()`，SmsSender 会在关闭时找它。
    """

    async def send(self, message: SmsMessage) -> str: ...
