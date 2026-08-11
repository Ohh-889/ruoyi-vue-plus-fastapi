"""短信设施的异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。

分类的依据和邮件一样是重试有没有用：服务商接口超时过一会儿可能就好了，模板没报备重试
一万次也一样。各家服务商的错误码体系互不相同（阿里云的 `isv.SMS_TEMPLATE_ILLEGAL`、
腾讯云的 `FailedOperation.TemplateIncorrectOrUnapproved`），映射不到这个问题上，所以由
各自的 transport 负责翻译成这三类。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class SmsError(Exception):
    """短信设施的异常基类。"""


class SmsConfigError(SmsError):
    """配置或凭据有问题：没启用、AccessKey 不对、业务模板没登记服务商模板号。

    重试不会变好，要人去改配置。
    """


class SmsMessageError(SmsError):
    """这条短信本身发不出去：号码格式不对、模板变量缺失或超长。

    问题出在调用方给的内容上，原样重发结果相同。
    """


class SmsDeliveryError(SmsError):
    """连不上服务商，或者对方限流、临时故障。

    稍后重试通常能成功。
    """


class SmsQuotaExceeded(SmsError):
    """这个号码今天的发送额度用完了。

    两个来源：本项目自己的 `DailyQuota`，以及服务商侧的单号日限（腾讯云的
    `LimitExceeded.PhoneNumberDailyLimit`）。归成一类是因为用户看到的是同一件事。

    今天之内重试都是这个结果，所以对外的提示要说清"明天再试"，不能笼统给"稍后再试"——
    后者会让前端按秒重试一整天。号码不进异常消息，理由同 SmsMessageError。
    """


# 由 app/main.py 在启动时登记进全局映射表。
SMS_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 配错了的责任在服务端，客户端重试也没用，所以是 500。登记它是为了让堆栈进日志，
    # 对外只给通用文案：原始异常里带着服务商的 AccessKey 和模板号。
    SmsConfigError: ErrorMapping(HTTPStatus.INTERNAL_SERVER_ERROR, "服务内部错误"),
    SmsMessageError: ErrorMapping(HTTPStatus.BAD_REQUEST, "短信内容不合法，请检查手机号"),
    SmsDeliveryError: ErrorMapping(
        HTTPStatus.SERVICE_UNAVAILABLE, "短信服务暂时不可用，请稍后再试", retry_after=5
    ),
    # 429 而不是 503：请求本身没毛病，是这个号今天发太多了。不给 Retry-After，那会让前端
    # 按秒去倒计时，而这里要等的是明天。
    SmsQuotaExceeded: ErrorMapping(
        HTTPStatus.TOO_MANY_REQUESTS, "今日短信发送次数已达上限，请明天再试"
    ),
}
