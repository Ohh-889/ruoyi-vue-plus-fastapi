"""腾讯云短信通道，直接调 SendSms 接口。

不用官方 SDK：`tencentcloud-sdk-python` 是同步的，放进事件循环要拿线程池包一层，而它替我们
做的实质只有下面那段签名。错误码翻译成本模块的四类异常、两层响应的解析，用不用 SDK 都得
自己写。接阿里云时这个文件的骨架可以照抄，换掉 `_authorization` 和响应解析即可。

三处和别家不一样、写错了不会有明显报错的地方：

- 号码要 E.164（`+8613800138000`）。项目只做国内 11 位号，所以区号写死在这里。
- `TemplateParamSet` 是**有序数组**，模板里写 `{1} {2}`，变量名根本不传。顺序约定见
  `SmsMessage.params`。
- **HTTP 200 不代表发出去了。** 鉴权和参数错误在 `Response.Error`，单个号码的发送结果在
  `Response.SendStatusSet[i].Code`，两层都要看。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime
from typing import Any

import httpx
import structlog

from app.infra.sms.config import SmsConfig
from app.infra.sms.exceptions import (
    SmsConfigError,
    SmsDeliveryError,
    SmsError,
    SmsMessageError,
    SmsQuotaExceeded,
)
from app.infra.sms.message import SmsMessage

logger = structlog.get_logger(__name__)

_HOST = "sms.tencentcloudapi.com"
_ENDPOINT = f"https://{_HOST}"
_SERVICE = "sms"
_ACTION = "SendSms"
_VERSION = "2021-01-11"
_ALGORITHM = "TC3-HMAC-SHA256"
_CONTENT_TYPE = "application/json; charset=utf-8"
# 参与签名的请求头，顺序和名字都必须和 canonical headers 里的一致
_SIGNED_HEADERS = "content-type;host;x-tc-action"

# 短信不是分地域的服务，填哪个地域都能发，控制台的默认值就是它。
DEFAULT_REGION = "ap-guangzhou"

# 国内号的区号。SmsSender 已经卡死了 11 位纯数字，走到这里的一定是国内号。
_COUNTRY_CODE = "+86"

# 一次发送的整体超时。发送在请求路径上，等到这个时长用户早就走了。
_TIMEOUT = 10.0

# 错误码 → 异常类。腾讯云的码是 `大类.小类` 两段式，只有需要精确到小类的写在这里。
_ERROR_BY_CODE: dict[str, type[SmsError]] = {
    # 签名、模板、SdkAppId 没报备或对不上号，重试一万次也一样，得有人去控制台改
    "FailedOperation.SignatureIncorrectOrUnapproved": SmsConfigError,
    "FailedOperation.TemplateIncorrectOrUnapproved": SmsConfigError,
    "FailedOperation.SmsSdkAppIdVerifyFail": SmsConfigError,
    "FailedOperation.MissingSignature": SmsConfigError,
    "FailedOperation.InsufficientBalanceInSmsPackage": SmsConfigError,
    # 服务商侧的单号日限。今天之内重试都是同一个结果，不能给"稍后再试"
    "LimitExceeded.PhoneNumberDailyLimit": SmsQuotaExceeded,
    "LimitExceeded.PhoneNumberSameContentDailyLimit": SmsQuotaExceeded,
}

# 认不出小类时按大类归。没列到的大类走 SmsDeliveryError，见 _translate。
_ERROR_BY_PREFIX: dict[str, type[SmsError]] = {
    # SecretId / SecretKey 不对。机器时钟和腾讯差过 5 分钟也落在这里
    # （AuthFailure.SignatureExpire），症状是配置全对却一直签名失败。
    "AuthFailure": SmsConfigError,
    "UnauthorizedOperation": SmsConfigError,
    "InvalidParameter": SmsMessageError,
    "InvalidParameterValue": SmsMessageError,
    "UnsupportedOperation": SmsMessageError,
}


class TencentTransport:
    """腾讯云短信。持有一个连接池，用完要 aclose。"""

    def __init__(self, config: SmsConfig, *, client: httpx.AsyncClient | None = None) -> None:
        self._config = config
        # 传 client 是给测试用的，可以塞 httpx.MockTransport 覆盖各种错误码而不打网络
        self._client = client or httpx.AsyncClient(timeout=_TIMEOUT)

    async def send(self, message: SmsMessage) -> str:
        body = json.dumps(
            {
                "PhoneNumberSet": [f"{_COUNTRY_CODE}{message.phone}"],
                "SmsSdkAppId": self._config.sdk_app_id,
                "SignName": message.sign_name,
                "TemplateId": message.template_id,
                "TemplateParamSet": list(message.params.values()),
            }
        )
        timestamp = int(time.time())

        try:
            response = await self._client.post(
                _ENDPOINT,
                content=body.encode(),
                headers={
                    "Authorization": self._authorization(body, timestamp),
                    "Content-Type": _CONTENT_TYPE,
                    "Host": _HOST,
                    "X-TC-Action": _ACTION,
                    "X-TC-Version": _VERSION,
                    "X-TC-Timestamp": str(timestamp),
                    "X-TC-Region": self._config.region or DEFAULT_REGION,
                },
            )
        except httpx.HTTPError as exc:
            raise SmsDeliveryError(f"连接腾讯云短信失败：{exc}") from exc

        return _receipt_from(response)

    async def aclose(self) -> None:
        await self._client.aclose()

    def _authorization(self, body: str, timestamp: int) -> str:
        """算 TC3-HMAC-SHA256 的 Authorization 头。

        时间戳必须用 UTC 推出日期：签名里的 date 和 X-TC-Timestamp 对不上会被判成过期签名。
        """
        date = datetime.fromtimestamp(timestamp, UTC).strftime("%Y-%m-%d")
        canonical_request = "\n".join(
            (
                "POST",
                "/",
                "",  # 没有 query string
                f"content-type:{_CONTENT_TYPE}\nhost:{_HOST}\nx-tc-action:{_ACTION.lower()}\n",
                _SIGNED_HEADERS,
                hashlib.sha256(body.encode()).hexdigest(),
            )
        )
        scope = f"{date}/{_SERVICE}/tc3_request"
        string_to_sign = "\n".join(
            (
                _ALGORITHM,
                str(timestamp),
                scope,
                hashlib.sha256(canonical_request.encode()).hexdigest(),
            )
        )

        # 签名密钥逐段派生，每一段都用上一段当 key
        secret = _hmac(f"TC3{self._config.access_key_secret}".encode(), date)
        secret = _hmac(secret, _SERVICE)
        secret = _hmac(secret, "tc3_request")
        signature = _hmac(secret, string_to_sign).hex()

        return (
            f"{_ALGORITHM} Credential={self._config.access_key_id}/{scope}, "
            f"SignedHeaders={_SIGNED_HEADERS}, Signature={signature}"
        )


def _hmac(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode(), hashlib.sha256).digest()


def _receipt_from(response: httpx.Response) -> str:
    """从响应里取回执号，两层里任何一层出错都翻译成异常抛出。"""
    if response.status_code != httpx.codes.OK:
        # 正常情况下腾讯云的业务错误也是 200，走到这里说明是网关或限流层挡的
        raise SmsDeliveryError(f"腾讯云短信返回 HTTP {response.status_code}")

    try:
        payload: dict[str, Any] = response.json()["Response"]
    except (ValueError, KeyError, TypeError) as exc:
        raise SmsDeliveryError("腾讯云短信返回了无法解析的响应") from exc

    request_id = payload.get("RequestId", "")
    if error := payload.get("Error"):
        raise _translate(error.get("Code", ""), error.get("Message", ""), request_id)

    statuses = payload.get("SendStatusSet") or []
    if not statuses:
        raise SmsDeliveryError(f"腾讯云短信没有返回发送结果，RequestId={request_id}")

    # 一次只发一个号码，所以只看第一条
    status = statuses[0]
    if status.get("Code") != "Ok":
        raise _translate(status.get("Code", ""), status.get("Message", ""), request_id)

    # SerialNo 才是能在控制台查到这条短信的流水号，RequestId 只标识这次 API 调用
    return str(status.get("SerialNo", ""))


def _translate(code: str, message: str, request_id: str) -> SmsError:
    """把腾讯云的错误码翻译成本模块的异常。

    认不出的码归到可重试那一类：对用户来说"稍后再试"是唯一能执行的建议，而 500 只会让
    前端弹一个"服务内部错误"。同时打一条 warning，好让这张表能被补全。
    """
    kind = _ERROR_BY_CODE.get(code) or _ERROR_BY_PREFIX.get(code.split(".")[0])
    if kind is None:
        logger.warning("腾讯云短信返回未登记的错误码", code=code, request_id=request_id)
        kind = SmsDeliveryError
    return kind(f"腾讯云短信 {code}：{message}（RequestId={request_id}）")
