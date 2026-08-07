"""v1 的对外契约。改这个包里任何一个文件就是在改 API 兼容性。

字段名沿用 RuoYi 的 SysLogininforBo / SysLogininforVo，迁过来的前端不用改。

这些类型不出这个包。用例收发的是 `listing.py` / `service.py` 里的内部类型，两边靠请求上的
`to_*()` 和响应上的 `from_*()` 接起来。出 v2 时新建一个 `api/v2/schemas/` 就够了，
`service.py` 一行不用动。

包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。
"""

from app.modules.logininfor.api.v1.schemas.login_info_export_row import LoginInfoExportRow
from app.modules.logininfor.api.v1.schemas.login_info_filter_query import LoginInfoFilterQuery
from app.modules.logininfor.api.v1.schemas.login_info_list_query import LoginInfoListQuery
from app.modules.logininfor.api.v1.schemas.login_info_response import LoginInfoResponse

__all__ = [
    "LoginInfoExportRow",
    "LoginInfoFilterQuery",
    "LoginInfoListQuery",
    "LoginInfoResponse",
]
