"""Excel 读写的异常。

只有整个文件级别的问题才抛异常：文件读不出来、缺列、行数超上限。单行校验失败是导入这个
用例的正常产出，收进 RowError 跟着批次交回调用方，抛出来会让第一个填错的用户中断整批导入，
然后他得反复上传才能找齐所有错。

对外文案挂 public_message 而不是让异常处理器用固定句子：缺了哪几列、上限是多少，用户得
知道了才能改。这些内容是我们自己拼的，不含原始异常信息。
"""

from __future__ import annotations


class ExcelError(Exception):
    """Excel 处理失败。"""


class ExcelFormatError(ExcelError):
    """文件读不出来：不是 Excel、已损坏、有密码，或者缺了声明过的列。"""

    def __init__(self, message: str, *, public_message: str | None = None) -> None:
        super().__init__(message)
        self.public_message = public_message or "文件无法解析，请使用下载的模板重新填写"


class ExcelFileTooLarge(ExcelError):
    """上传的文件超过大小上限。

    在解析之前拦。calamine 解析多快都要先把整个文件收下来，等读到行数上限时带宽和磁盘
    已经花掉了。
    """

    def __init__(self, message: str, *, public_message: str | None = None) -> None:
        super().__init__(message)
        self.public_message = public_message or message


class ExcelTooManyRows(ExcelError):
    """行数超过上限。"""

    def __init__(self, message: str, *, public_message: str | None = None) -> None:
        super().__init__(message)
        self.public_message = public_message or message
