"""一个字典类型的对外表示。列表、详情、下拉框和写入的响应都是它。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import format_datetime, serialize_long
from app.modules.dict.service import DictTypeView


class DictTypeResponse(BaseModel):
    """一个字典类型，对应 RuoYi SysDictTypeVo。"""

    model_config = ConfigDict(populate_by_name=True)

    dict_id: int | str = Field(alias="dictId")
    dict_name: str = Field(alias="dictName")
    dict_type: str = Field(alias="dictType")
    remark: str | None = None
    create_time: str | None = Field(None, alias="createTime")

    @classmethod
    def from_view(cls, view: DictTypeView) -> DictTypeResponse:
        return cls(
            dict_id=serialize_long(view.id),
            dict_name=view.dict_name,
            dict_type=view.dict_type,
            remark=view.remark,
            create_time=format_datetime(view.created_at),
        )
