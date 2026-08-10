"""对象存储设施的异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。

分类的依据和短信、邮件一样是重试有没有用：桶不存在、AccessKey 不对，重试一万次也一样；
连不上 MinIO、对方 5xx，过一会儿多半就好了。各家服务商的错误码互不相同（S3 的
`NoSuchBucket`、`SignatureDoesNotMatch`、`AccessDenied`），由 `client.py` 统一翻译成这两类。

原始异常里带着 endpoint、桶名和 AccessKey，所以对外文案是固定句子，细节只进日志。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class OssError(Exception):
    """对象存储设施的异常基类。"""


class OssConfigError(OssError):
    """配置或凭据有问题：endpoint 填错、桶不存在、AccessKey 没权限。

    重试不会变好，要人去改配置。
    """


class OssTransferError(OssError):
    """连不上对象存储，或者对方限流、临时故障。

    稍后重试通常能成功。
    """


class OssObjectNotFound(OssError):
    """桶里没有这个对象。

    和"库里没有这条记录"是两回事：走到这里说明 `sys_oss` 有记录，但文件被人绕过后台从桶里
    删掉了。分开是为了让排查有方向 —— 一个是数据没了，一个是数据和文件对不上。
    """


# 由 app/bootstrap.py 在启动时登记进全局映射表，见 app/api/error_mappings.py。
OSS_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 配错了的责任在服务端，客户端重试也没用，所以是 500。登记它是为了让堆栈进日志，
    # 对外只给通用文案。
    OssConfigError: ErrorMapping(HTTPStatus.INTERNAL_SERVER_ERROR, "服务内部错误"),
    OssObjectNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "文件不存在"),
    OssTransferError: ErrorMapping(
        HTTPStatus.SERVICE_UNAVAILABLE, "文件服务暂时不可用，请稍后再试", retry_after=5
    ),
}
