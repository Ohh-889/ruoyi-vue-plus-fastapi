"""一条字典数据的对外表示。列表、详情、按类型取和写入的响应都是它。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.serialization import format_datetime, serialize_long
from app.modules.dict.service import DictDataView


class DictDataResponse(BaseModel):
    """一条字典数据，对应 RuoYi SysDictDataVo。

    `cssClass` 和 `listClass` 是给前端渲染用的样式名（标签色之类），后端不解释它们的含义，原样
    存原样回。
    """

    model_config = ConfigDict(populate_by_name=True)

    dict_code: int | str = Field(alias="dictCode")
    dict_sort: int = Field(alias="dictSort")
    dict_label: str = Field(alias="dictLabel")
    dict_value: str = Field(alias="dictValue")
    dict_type: str = Field(alias="dictType")
    css_class: str | None = Field(None, alias="cssClass")
    list_class: str | None = Field(None, alias="listClass")
    is_default: str = Field(alias="isDefault")
    remark: str | None = None
    create_time: str | None = Field(None, alias="createTime")

    @classmethod
    def from_view(cls, view: DictDataView) -> DictDataResponse:
        return cls(
            dict_code=serialize_long(view.id),
            dict_sort=view.dict_sort,
            dict_label=view.dict_label,
            dict_value=view.dict_value,
            dict_type=view.dict_type,
            css_class=view.css_class,
            list_class=view.list_class,
            is_default=view.is_default,
            remark=view.remark,
            create_time=format_datetime(view.created_at),
        )
