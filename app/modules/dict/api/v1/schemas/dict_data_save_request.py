"""新增字典数据的请求体。修改在它基础上加一个 id，见 `dict_data_update_request.py`。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.dict.constants import (
    CSS_CLASS_MAX_LENGTH,
    DICT_LABEL_MAX_LENGTH,
    DICT_TYPE_MAX_LENGTH,
    DICT_TYPE_PATTERN,
    DICT_VALUE_MAX_LENGTH,
    LIST_CLASS_MAX_LENGTH,
    REMARK_MAX_LENGTH,
    YesNo,
)
from app.modules.dict.service import DictDataDraft


class DictDataSaveRequest(BaseModel):
    """新增字典数据的请求体，对应 RuoYi SysDictDataBo。

    `dictSort` 是必填。RuoYi 的 Bo 允许它为空，那一列又 not null，漏传要等到 INSERT 才炸成一个
    500；前端的字典表单本来就带着这个输入框。
    """

    model_config = ConfigDict(populate_by_name=True)

    dict_type: str = Field(
        alias="dictType",
        min_length=1,
        max_length=DICT_TYPE_MAX_LENGTH,
        pattern=DICT_TYPE_PATTERN,
        description="字典类型",
    )
    dict_label: str = Field(
        alias="dictLabel",
        min_length=1,
        max_length=DICT_LABEL_MAX_LENGTH,
        description="字典标签",
    )
    dict_value: str = Field(
        alias="dictValue",
        min_length=1,
        max_length=DICT_VALUE_MAX_LENGTH,
        description="字典键值",
    )
    dict_sort: int = Field(0, alias="dictSort", ge=0, description="字典排序")
    css_class: str | None = Field(None, alias="cssClass", max_length=CSS_CLASS_MAX_LENGTH)
    list_class: str | None = Field(None, alias="listClass", max_length=LIST_CLASS_MAX_LENGTH)
    is_default: YesNo = Field(YesNo.NO, alias="isDefault", description="是否默认（Y是 N否）")
    remark: str | None = Field(None, max_length=REMARK_MAX_LENGTH)

    def to_draft(self) -> DictDataDraft:
        return DictDataDraft(
            dict_type=self.dict_type,
            dict_label=self.dict_label,
            dict_value=self.dict_value,
            dict_sort=self.dict_sort,
            css_class=self.css_class,
            list_class=self.list_class,
            is_default=self.is_default,
            remark=self.remark,
        )
