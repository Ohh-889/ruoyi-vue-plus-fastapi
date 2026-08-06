"""v1 的对外契约。改这个包里任何一个文件就是在改 API 兼容性。

字段名沿用 RuoYi 的 SysNoticeBo / SysNoticeVo，迁过来的前端不用改。

这些类型不出这个包。用例收发的是 `listing.py` / `service.py` 里的内部类型，两边靠请求体上的
`to_*()` 和响应体上的 `from_*()` 接起来。出 v2 时新建一个 `api/v2/schemas/` 就够了，
`service.py` 一行不用动。

一个契约一个文件。`notice_update_request.py` 只是给新增的请求体加了个 id，所以继承着
`notice_save_request.py`——两个请求体的字段必须一起变，分开写会漏。

包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。
"""

from app.modules.notice.api.v1.schemas.notice_list_query import NoticeListQuery
from app.modules.notice.api.v1.schemas.notice_response import NoticeResponse
from app.modules.notice.api.v1.schemas.notice_save_request import NoticeSaveRequest
from app.modules.notice.api.v1.schemas.notice_update_request import NoticeUpdateRequest

__all__ = [
    "NoticeListQuery",
    "NoticeResponse",
    "NoticeSaveRequest",
    "NoticeUpdateRequest",
]
