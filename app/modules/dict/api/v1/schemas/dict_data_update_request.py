"""修改字典数据的请求体。"""

from __future__ import annotations

from pydantic import Field

from app.modules.dict.api.v1.schemas.dict_data_save_request import DictDataSaveRequest


class DictDataUpdateRequest(DictDataSaveRequest):
    """新增那份加一个 id。继承是为了让两个请求体的字段一起变，分开写会漏。"""

    dict_code: int = Field(alias="dictCode", gt=0, description="字典编码")
