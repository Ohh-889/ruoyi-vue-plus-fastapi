"""用例和业务规则的测试：用内存替身，不连 redis、不画图。

**这个模块的业务规则全在 service.py**（普通档），所以规则测试也集中在这里。
"""

from __future__ import annotations

import pytest

from app.modules.captcha.exceptions import CaptchaExpired, CaptchaMismatch
from app.modules.captcha.service import CaptchaService, answer_matches
from tests.modules.captcha.conftest import (
    InMemoryCaptchaRepository,
    StubCaptchaGenerator,
)

# --- 出题 -------------------------------------------------------------------


async def test_issuing_returns_the_image_and_stores_the_answer(
    service: CaptchaService,
    repository: InMemoryCaptchaRepository,
    generator: StubCaptchaGenerator,
) -> None:
    response = await service.issue()

    assert response.captcha_enabled
    assert response.img == generator.image
    assert response.uuid is not None
    # 答案存在同一个 uuid 下，登录时才取得回来
    assert repository.saved[response.uuid] == generator.code


async def test_the_answer_never_leaves_through_the_response(
    service: CaptchaService, generator: StubCaptchaGenerator
) -> None:
    response = await service.issue()

    assert generator.code not in response.model_dump_json()


async def test_two_issues_get_different_ids(service: CaptchaService) -> None:
    first = await service.issue()
    second = await service.issue()

    assert first.uuid != second.uuid


async def test_a_disabled_captcha_draws_nothing_and_touches_no_storage(
    repository: InMemoryCaptchaRepository, generator: StubCaptchaGenerator
) -> None:
    service = CaptchaService(repository, generator, enabled=False)

    response = await service.issue()

    assert not response.captcha_enabled
    assert response.uuid is None
    assert response.img is None
    assert generator.calls == 0
    assert repository.saved == {}


# --- 验答案 -----------------------------------------------------------------


async def test_verifying_the_right_answer_passes(
    service: CaptchaService, generator: StubCaptchaGenerator
) -> None:
    response = await service.issue()
    assert response.uuid is not None

    await service.verify(response.uuid, generator.code)


async def test_a_captcha_cannot_be_verified_twice(
    service: CaptchaService, generator: StubCaptchaGenerator
) -> None:
    # 回归测试：取出即作废。留着的话同一张图可以被反复提交试答案
    response = await service.issue()
    assert response.uuid is not None
    await service.verify(response.uuid, generator.code)

    with pytest.raises(CaptchaExpired):
        await service.verify(response.uuid, generator.code)


async def test_a_wrong_answer_also_burns_the_captcha(
    service: CaptchaService, repository: InMemoryCaptchaRepository
) -> None:
    # 答错之后必须换一张新的，否则就是无限次重试
    response = await service.issue()
    assert response.uuid is not None

    with pytest.raises(CaptchaMismatch):
        await service.verify(response.uuid, "WRONG")

    assert repository.saved == {}


async def test_verifying_an_unknown_id_reports_expiry(service: CaptchaService) -> None:
    with pytest.raises(CaptchaExpired):
        await service.verify("does-not-exist", "AB12")


# --- 比对规则 ---------------------------------------------------------------


def test_the_same_answer_matches() -> None:
    assert answer_matches("AB12", "AB12")


def test_matching_ignores_case_because_users_type_lowercase() -> None:
    assert answer_matches("AB12", "ab12")
    assert answer_matches("AB12", "Ab12")


def test_matching_ignores_surrounding_whitespace() -> None:
    assert answer_matches("AB12", "  ab12 ")


def test_a_wrong_answer_does_not_match() -> None:
    assert not answer_matches("AB12", "AB13")


def test_an_empty_submission_never_matches() -> None:
    assert not answer_matches("AB12", "")
    assert not answer_matches("AB12", "   ")


def test_an_empty_expected_answer_never_matches() -> None:
    # 回归测试：空答案会让任何输入都算对，等于验证码形同虚设
    assert not answer_matches("", "")
    assert not answer_matches("", "anything")


def test_a_numeric_answer_of_zero_still_works() -> None:
    # 算术验证码算出 0 是完全正常的，别被判空那条兜底误伤
    assert answer_matches("0", "0")
