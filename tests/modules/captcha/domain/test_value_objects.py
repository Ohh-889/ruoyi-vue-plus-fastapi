"""领域层纯单测：不起 app、不连 IO。"""

from __future__ import annotations

import pytest

from app.modules.captcha.domain.value_objects import Captcha, CaptchaCode


def test_the_same_answer_matches() -> None:
    code = CaptchaCode("AB12")

    assert code.matches("AB12")


def test_matching_ignores_case_because_users_type_lowercase() -> None:
    code = CaptchaCode("AB12")

    assert code.matches("ab12")
    assert code.matches("Ab12")


def test_matching_ignores_surrounding_whitespace() -> None:
    code = CaptchaCode("AB12")

    assert code.matches("  ab12 ")


def test_a_wrong_answer_does_not_match() -> None:
    code = CaptchaCode("AB12")

    assert not code.matches("AB13")


def test_an_empty_submission_never_matches() -> None:
    # 回归测试：答案非空是构造时的不变量，靠它才能保证空输入不会蒙混过关
    code = CaptchaCode("AB12")

    assert not code.matches("")
    assert not code.matches("   ")


def test_an_empty_answer_is_rejected_at_construction() -> None:
    with pytest.raises(ValueError):
        CaptchaCode("   ")


def test_a_numeric_answer_of_zero_is_allowed() -> None:
    # 算术验证码算出 0 是完全正常的，别被"非空"那条不变量误伤
    code = CaptchaCode("0")

    assert code.matches("0")


def test_a_captcha_carries_the_answer_apart_from_the_image() -> None:
    # 算术验证码里两者本来就不同：图上是 3+5=?，答案是 8
    captcha = Captcha(code=CaptchaCode("8"), image_base64="aW1n")

    assert captcha.code.value == "8"
    assert captcha.image_base64 == "aW1n"
