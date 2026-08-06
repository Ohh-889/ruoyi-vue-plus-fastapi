"""新增字典类型的请求体。修改在它基础上加一个 id，见 `dict_type_update_request.py`。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.dict.constants import (
    DICT_NAME_MAX_LENGTH,
    DICT_TYPE_MAX_LENGTH,
    DICT_TYPE_PATTERN,
    REMARK_MAX_LENGTH,
)
from app.modules.dict.service import DictTypeDraft


class DictTypeSaveRequest(BaseModel):
    """新增字典类型的请求体，对应 RuoYi SysDictTypeBo。

    `dictType` 的格式和 RuoYi 的 RegexConstants.DICTIONARY_TYPE 一致：字母开头，往后只能是小写
    字母、数字和下划线。前端拿它当对象的 key 用，放开大小写会出现只差一个字母的两个类型。
    """

    model_config = ConfigDict(populate_by_name=True)

    dict_name: str = Field(
        alias="dictName",
        min_length=1,
        max_length=DICT_NAME_MAX_LENGTH,
        description="字典名称",
    )
    dict_type: str = Field(
        alias="dictType",
        min_length=1,
        max_length=DICT_TYPE_MAX_LENGTH,
        pattern=DICT_TYPE_PATTERN,
        description="字典类型，字母开头，只能是小写字母、数字和下划线",
    )
    remark: str | None = Field(None, max_length=REMARK_MAX_LENGTH)

    def to_draft(self) -> DictTypeDraft:
        return DictTypeDraft(
            dict_name=self.dict_name,
            dict_type=self.dict_type,
            remark=self.remark,
        )
