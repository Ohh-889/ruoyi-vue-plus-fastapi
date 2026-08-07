"""v1 的对外契约。改这个包里任何一个文件就是在改 API 兼容性。

字段名沿用 RuoYi 的 SysDictTypeBo / SysDictTypeVo / SysDictDataBo / SysDictDataVo，迁过来的
前端不用改。

这些类型不出这个包。用例收发的是 `listing.py` / `service.py` 里的内部类型，两边靠请求体上的
`to_*()` 和响应体上的 `from_*()` 接起来。出 v2 时新建一个 `api/v2/schemas/` 就够了，
`service.py` 一行不用动。

一个契约一个文件。两个 update 请求体只是给对应的新增请求体加了个 id，所以继承着它，两个请求
体的字段必须一起变，分开写会漏。

包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。
"""

from app.modules.dict.api.v1.schemas.dict_data_export_row import DictDataExportRow
from app.modules.dict.api.v1.schemas.dict_data_filter_query import DictDataFilterQuery
from app.modules.dict.api.v1.schemas.dict_data_list_query import DictDataListQuery
from app.modules.dict.api.v1.schemas.dict_data_response import DictDataResponse
from app.modules.dict.api.v1.schemas.dict_data_save_request import DictDataSaveRequest
from app.modules.dict.api.v1.schemas.dict_data_update_request import DictDataUpdateRequest
from app.modules.dict.api.v1.schemas.dict_type_export_row import DictTypeExportRow
from app.modules.dict.api.v1.schemas.dict_type_filter_query import DictTypeFilterQuery
from app.modules.dict.api.v1.schemas.dict_type_list_query import DictTypeListQuery
from app.modules.dict.api.v1.schemas.dict_type_response import DictTypeResponse
from app.modules.dict.api.v1.schemas.dict_type_save_request import DictTypeSaveRequest
from app.modules.dict.api.v1.schemas.dict_type_update_request import DictTypeUpdateRequest

__all__ = [
    "DictDataExportRow",
    "DictDataFilterQuery",
    "DictDataListQuery",
    "DictDataResponse",
    "DictDataSaveRequest",
    "DictDataUpdateRequest",
    "DictTypeExportRow",
    "DictTypeFilterQuery",
    "DictTypeListQuery",
    "DictTypeResponse",
    "DictTypeSaveRequest",
    "DictTypeUpdateRequest",
]
