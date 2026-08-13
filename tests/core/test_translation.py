"""响应字段翻译：备表、查表、漏备。

这里只验机制。哪条路由该备哪张表，由各模块自己的路由测试盯。
"""

from typing import Annotated

import pytest
from pydantic import BaseModel
from pydantic_core import PydanticSerializationError

from app.core.translation import (
    Translated,
    TransType,
    UntranslatedFieldError,
    provide_translations,
    translations_scope,
)


class Row(BaseModel):
    avatar: Annotated[int | None, Translated(TransType.OSS_ID_TO_URL)] = None


def test_a_translated_field_serializes_to_the_value_in_the_table() -> None:
    with translations_scope(TransType.OSS_ID_TO_URL, {7: "https://cdn.test/7.png"}):
        dumped = Row(avatar=7).model_dump()

    assert dumped == {"avatar": "https://cdn.test/7.png"}


def test_an_id_missing_from_the_table_comes_back_as_null() -> None:
    """文件被删了，引用它的那一行还在。那一行显示成"没有"，不是整页翻不出来。"""
    with translations_scope(TransType.OSS_ID_TO_URL, {}):
        dumped = Row(avatar=7).model_dump()

    assert dumped == {"avatar": None}


def test_serializing_without_a_table_fails_loudly() -> None:
    """漏备表要炸在开发期。静默回 null 的话，线上表现是所有人的头像一起消失。

    接到的是 pydantic 包了一层的那个异常，`UntranslatedFieldError` 的消息在它里面。
    """
    with pytest.raises(PydanticSerializationError, match=UntranslatedFieldError.__name__):
        Row(avatar=7).model_dump()


def test_a_row_without_a_value_needs_no_table() -> None:
    """没头像的人不该逼着调用方去备表。"""
    assert Row().model_dump() == {"avatar": None}


def test_providing_twice_merges_instead_of_replacing() -> None:
    """一次响应里两批 id 分头取时，后备的那批不能把先备的顶掉。"""
    with translations_scope(TransType.OSS_ID_TO_URL, {7: "https://cdn.test/7.png"}):
        provide_translations(TransType.OSS_ID_TO_URL, {8: "https://cdn.test/8.png"})

        assert Row(avatar=7).model_dump() == {"avatar": "https://cdn.test/7.png"}
        assert Row(avatar=8).model_dump() == {"avatar": "https://cdn.test/8.png"}


def test_the_table_is_gone_once_the_scope_is_left() -> None:
    with translations_scope(TransType.OSS_ID_TO_URL, {7: "https://cdn.test/7.png"}):
        pass

    with pytest.raises(PydanticSerializationError):
        Row(avatar=7).model_dump()


def test_translation_leaves_the_inbound_value_alone() -> None:
    """只挂序列化。收进来的还是那个 id，翻译结果不会被当成新值写回去。"""
    assert Row(avatar=7).avatar == 7


def test_declaring_it_on_a_non_int_field_fails_at_import_time() -> None:
    with pytest.raises(TypeError):

        class Bad(BaseModel):
            avatar: Annotated[str, Translated(TransType.OSS_ID_TO_URL)]
