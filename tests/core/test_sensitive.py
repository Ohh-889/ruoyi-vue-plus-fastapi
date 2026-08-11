from typing import Annotated

import pytest
from pydantic import BaseModel

from app.core.sensitive import Sensitive, Strategy, can_see, guard_scope, mask


def test_mask_keeps_the_two_ends() -> None:
    assert mask("17640125371", 3, 4) == "176****5371"


def test_mask_covers_everything_when_the_ends_would_overlap() -> None:
    """两头留不够时整串打码，不是原样返回，也不是拼出一个比原值还长的串。"""
    assert mask("1234567", 3, 4) == "*******"
    assert mask("13", 3, 4) == "**"


def test_mask_can_hide_the_original_length() -> None:
    assert mask("abcdefghij", 2, 2, fixed=3) == "ab***ij"


def test_mask_rejects_negative_lengths() -> None:
    with pytest.raises(ValueError):
        mask("abc", -1, 2)


@pytest.mark.parametrize(
    ("strategy", "value", "expected"),
    [
        (Strategy.PHONE, "17640125371", "176****5371"),
        (Strategy.ID_CARD, "210397198608215431", "210***********5431"),
        (Strategy.BANK_CARD, "6226456952351452853", "6226***********2853"),
        (Strategy.EMAIL, "zhangsan@example.com", "z***@example.com"),
        (Strategy.CHINESE_NAME, "张三丰", "张**"),
        (Strategy.ADDRESS, "北京市朝阳区某某四合院1203室", "北京市朝阳区某某********"),
        (Strategy.IPV4, "192.168.1.7", "192.*.*.*"),
    ],
)
def test_each_strategy_masks_its_shape(strategy: Strategy, value: str, expected: str) -> None:
    assert Sensitive(strategy).apply(value) == expected


def test_an_email_without_an_at_sign_is_masked_as_a_plain_string() -> None:
    """本项目校验过格式，但这个值也可能来自历史数据，不能因为找不到 @ 就整串露出去。"""
    assert Sensitive(Strategy.EMAIL).apply("zhangsan") == "z*******"


def test_nothing_is_visible_without_a_guard() -> None:
    """匿名接口、定时任务、脚本都走这条路。默认放行的话漏设上下文没有任何地方报错。"""
    assert not can_see(())
    assert not can_see(("system:user:edit",))


def test_the_guard_decides_per_field() -> None:
    with guard_scope(lambda perms: "system:user:edit" in perms):
        assert can_see(("system:user:edit",))
        assert not can_see(("system:user:query",))


def test_guard_scope_restores_the_previous_guard() -> None:
    with guard_scope(lambda _perms: True):
        with guard_scope(lambda _perms: False):
            assert not can_see(())

        assert can_see(())


def test_empty_and_null_values_pass_through_untouched() -> None:
    """空串盖成 *** 会让前端把"没填"显示成"填了但看不见"。"""
    spec = Sensitive(Strategy.PHONE)

    assert spec.apply(None) is None
    assert spec.apply("") == ""


def test_perms_must_be_a_collection_not_a_bare_string() -> None:
    with pytest.raises(TypeError):
        Sensitive(Strategy.PHONE, perms="system:user:edit")  # type: ignore[arg-type]


def test_marking_a_non_string_field_fails_at_import_time() -> None:
    """静默失效比报错难查得多：字段看着标了脱敏，输出的却一直是明文。"""
    with pytest.raises(TypeError):

        class Row(BaseModel):
            user_id: Annotated[int, Sensitive(Strategy.PHONE)]


class _User(BaseModel):
    phone: Annotated[str, Sensitive(Strategy.PHONE, perms=["system:user:edit"])]
    email: Annotated[str | None, Sensitive(Strategy.EMAIL)] = None
    nickname: str = "爱丽丝"


def test_serialization_masks_by_default() -> None:
    dumped = _User(phone="17640125371", email="a@b.com").model_dump()

    assert dumped == {"phone": "176****5371", "email": "a***@b.com", "nickname": "爱丽丝"}


def test_serialization_only_unmasks_the_fields_the_guard_allows() -> None:
    """email 没声明 perms，拿着 system:user:edit 也看不见——那是"只有管理员能看"的意思。"""
    user = _User(phone="17640125371", email="a@b.com")

    with guard_scope(lambda perms: "system:user:edit" in perms):
        dumped = user.model_dump()

    assert dumped["phone"] == "17640125371"
    assert dumped["email"] == "a***@b.com"


def test_validation_is_untouched_by_the_annotation() -> None:
    """脱敏只挂在序列化上。改了入站校验的话，掩码会被当成真值写回库里。"""
    assert _User(phone="17640125371").phone == "17640125371"
