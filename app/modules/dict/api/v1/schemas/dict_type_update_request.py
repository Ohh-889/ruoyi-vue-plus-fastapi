"""修改字典类型的请求体。"""

from __future__ import annotations

from pydantic import Field

from app.modules.dict.api.v1.schemas.dict_type_save_request import DictTypeSaveRequest


class DictTypeUpdateRequest(DictTypeSaveRequest):
    """新增那份加一个 id。继承是为了让两个请求体的字段一起变，分开写会漏。"""

    dict_id: int = Field(alias="dictId", gt=0, description="字典主键")
