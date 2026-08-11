"""oss 模块的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。异常消息里带着主键和配置名，那只进
日志；对外文案是固定句子。

和 `app/infra/oss/exceptions.py` 的分工：那边是"连不上桶、桶里没这个对象"，这边是"库里这条
记录不对、这次请求不合法"。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class OssBusinessError(Exception):
    """oss 模块的业务异常基类。"""


class OssNotFound(OssBusinessError):
    """文件主键在库里没有对应的行。"""

    def __init__(self, oss_id: int) -> None:
        super().__init__(f"文件不存在：{oss_id}")
        self.oss_id = oss_id


class OssConfigNotFound(OssBusinessError):
    """存储配置的主键或配置名在库里没有对应的行。"""

    def __init__(self, identifier: int | str) -> None:
        super().__init__(f"存储配置不存在：{identifier}")
        self.identifier = identifier


class OssConfigKeyDuplicated(OssBusinessError):
    """同一个租户下已经有同名的存储配置了。"""

    def __init__(self, config_key: str) -> None:
        super().__init__(f"配置key已存在：{config_key}")
        self.config_key = config_key


class BuiltinOssConfigNotDeletable(OssBusinessError):
    """内置的存储配置删不掉。

    历史文件的 `sys_oss.service` 记着配置名，配置删了就再也找不到该连哪个桶 —— 那些文件
    既下载不了也删不掉。改配置内容照常允许。
    """

    def __init__(self, config_id: int) -> None:
        super().__init__(f"系统内置配置不能删除：{config_id}")
        self.config_id = config_id


class DefaultOssConfigMissing(OssBusinessError):
    """当前租户一条默认存储配置都没有，不知道该往哪个桶传。

    是部署漏了初始化数据，或者有人把唯一那条默认配置删了 / 改成了非默认。
    """


class EmptyUploadFile(OssBusinessError):
    """上传的文件是空的，或者根本没带文件名。"""


class UploadTicketExpired(OssBusinessError):
    """直传凭证不存在、已过期，或者已经确认过了。

    三种情况故意不分开：分开就等于告诉调用方"这个 token 存在过"，而 token 是别人也能猜的
    随机串。对前端来说处理方式也一样 —— 重新走一遍签发。
    """


class UploadedObjectMissing(OssBusinessError):
    """凭证是对的，但桶里没有这个对象。

    正常来源是前端拿了凭证却没真的传，或者传到一半断了。不登记记录 —— 登记出来的是一条点开
    404 的死链。
    """

    def __init__(self, object_key: str) -> None:
        super().__init__(f"对象未上传到桶里：{object_key}")
        self.object_key = object_key


class UploadFileTooLarge(OssBusinessError):
    """上传的文件超过了允许的大小。"""

    def __init__(self, size: int, limit: int) -> None:
        super().__init__(f"文件过大：{size} 字节，上限 {limit} 字节")
        self.size = size
        self.limit = limit


# 由 app/bootstrap.py 在启动时登记进全局映射表，挂在 manifest.py 上。
OSS_MODULE_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    OssNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "文件不存在"),
    OssConfigNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "存储配置不存在"),
    OssConfigKeyDuplicated: ErrorMapping(HTTPStatus.CONFLICT, "配置key已存在"),
    BuiltinOssConfigNotDeletable: ErrorMapping(HTTPStatus.CONFLICT, "系统内置配置不允许删除"),
    # 配错了的责任在服务端，客户端换个请求也一样，所以是 500 加通用文案。真实原因进日志。
    DefaultOssConfigMissing: ErrorMapping(HTTPStatus.INTERNAL_SERVER_ERROR, "服务内部错误"),
    EmptyUploadFile: ErrorMapping(HTTPStatus.BAD_REQUEST, "上传文件不能为空"),
    # 410 而不是 404：这个 token 大概率**曾经**有效，只是过期或用过了。前端据此直接重走一遍
    # 签发，而 404 会被理解成"接口路径错了"。
    UploadTicketExpired: ErrorMapping(HTTPStatus.GONE, "上传凭证已失效，请重新上传"),
    UploadedObjectMissing: ErrorMapping(HTTPStatus.BAD_REQUEST, "文件尚未上传完成"),
    # 413 而不是 400：网关和前端都认这个码，前端据此提示"换个小点的文件"而不是"参数错误"。
    UploadFileTooLarge: ErrorMapping(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "上传文件超过大小限制"),
}
