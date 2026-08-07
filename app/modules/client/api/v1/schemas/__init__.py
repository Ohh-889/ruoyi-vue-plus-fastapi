"""v1 的对外契约。改这个包里任何一个文件就是在改 API 兼容性。

字段名沿用 RuoYi 的 SysClientBo / SysClientVo，迁过来的前端不用改。

这些类型不出这个包。用例收发的是 `listing.py` / `service.py` 里的内部类型，两边靠请求体上的
`to_*()` 和响应体上的 `from_*()` 接起来。出 v2 时新建一个 `api/v2/schemas/` 就够了，
`service.py` 一行不用动。

一个契约一个文件。修改请求体只是给新增请求体加了个 id，所以继承着它，两个请求体的字段必须
一起变，分开写会漏。

包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。
"""

from app.modules.client.api.v1.schemas.client_export_row import ClientExportRow
from app.modules.client.api.v1.schemas.client_filter_query import ClientFilterQuery
from app.modules.client.api.v1.schemas.client_list_query import ClientListQuery
from app.modules.client.api.v1.schemas.client_response import ClientResponse
from app.modules.client.api.v1.schemas.client_save_request import ClientSaveRequest
from app.modules.client.api.v1.schemas.client_status_request import ClientStatusRequest
from app.modules.client.api.v1.schemas.client_update_request import ClientUpdateRequest

__all__ = [
    "ClientExportRow",
    "ClientFilterQuery",
    "ClientListQuery",
    "ClientResponse",
    "ClientSaveRequest",
    "ClientStatusRequest",
    "ClientUpdateRequest",
]
