"""xlsx 下载响应。

用 FileResponse 按块发磁盘上的文件，不把字节读进内存 —— 那样写入侧 constant_memory
省下来的内存在这里又花回去了。

文件发完由后台任务删掉。这是 xlsx 下载唯一一处不走 R 信封的地方：二进制文件没有信封可包，
所以端点上要写 response_model=None 并在 responses 里声明 content type，让 Swagger 画的
东西和真实返回一致。
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

import structlog
from starlette.background import BackgroundTask
from starlette.responses import FileResponse

logger = structlog.get_logger(__name__)

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def xlsx_response(path: Path, filename: str) -> FileResponse:
    """把导出好的文件发出去，发完删掉临时文件。"""
    return FileResponse(
        path,
        media_type=XLSX_MEDIA_TYPE,
        headers={"content-disposition": content_disposition(filename)},
        background=BackgroundTask(_remove, path),
    )


def content_disposition(filename: str) -> str:
    """filename 和 filename* 两份都给。

    中文文件名只能靠 RFC 5987 的 filename* 传，但老客户端不认它；认得的客户端会优先用它，
    所以两个都给是兼容性最好的写法。ASCII 那份把非 ASCII 字符换成下划线，退到它的客户端
    至少还能存下文件。
    """
    fallback = "".join(
        char if 32 <= ord(char) < 127 and char not in '"\\' else "_" for char in filename
    )
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename, safe='')}"


def _remove(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        # 响应已经发出去了，这里抛也回不到客户端。留日志让人去清临时目录。
        logger.exception("导出的临时文件删不掉", path=str(path))
