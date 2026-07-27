"""邮件设施的异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。

分类的依据是重试有没有用：连不上服务器过一会儿可能就好了，地址写错了重试一万次也一样。
SMTP 自己的异常层级按协议阶段分（连接、认证、命令响应），映射不到这个问题上，所以
发信时会把它翻译成这三类。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class MailError(Exception):
    """邮件设施的异常基类。"""


class MailConfigError(MailError):
    """配置或凭据有问题：没启用、TLS 开关冲突、认证失败。

    重试不会变好，要人去改配置。
    """


class MailMessageError(MailError):
    """这封信本身不合法：标题带换行、地址格式不对、收件人被服务器拒绝。

    问题出在调用方给的内容上，原样重发结果相同。
    """


class MailDeliveryError(MailError):
    """连不上 SMTP 服务器，或者交互中途失败。

    多数是网络抖动或对方限流，稍后重试通常能成功。
    """


# 由 app/main.py 在启动时登记进全局映射表。
MAIL_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 配错了的责任在服务端，客户端重试也没用，所以是 500。登记它是为了让堆栈进日志，
    # 对外只给通用文案：原始异常里带着 SMTP 主机名和账号。
    MailConfigError: ErrorMapping(HTTPStatus.INTERNAL_SERVER_ERROR, "服务内部错误"),
    # 调用方传的收件人或标题有问题，属于请求内容不合规
    MailMessageError: ErrorMapping(HTTPStatus.BAD_REQUEST, "邮件内容不合法，请检查收件人和标题"),
    MailDeliveryError: ErrorMapping(
        HTTPStatus.SERVICE_UNAVAILABLE, "邮件服务暂时不可用，请稍后再试", retry_after=5
    ),
}
