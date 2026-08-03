"""用例和业务规则的测试，用内存替身，不连 redis、不画图。

本模块的业务规则都在 service.py，所以规则测试也集中在这里。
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
    challenge = await service.issue()

    assert challenge is not None
    assert challenge.image_base64 == generator.image
    # 答案存在同一个标识下，登录时才取得回来
    assert repository.saved[challenge.challenge_id] == generator.code


async def test_the_answer_never_leaves_through_the_challenge(
    service: CaptchaService, generator: StubCaptchaGenerator
) -> None:
    challenge = await service.issue()

    assert challenge is not None
    assert generator.code not in (challenge.challenge_id, challenge.image_base64)


async def test_two_issues_get_different_ids(service: CaptchaService) -> None:
    first = await service.issue()
    second = await service.issue()

    assert first is not None and second is not None
    assert first.challenge_id != second.challenge_id


async def test_a_disabled_captcha_draws_nothing_and_touches_no_storage(
    repository: InMemoryCaptchaRepository, generator: StubCaptchaGenerator
) -> None:
    service = CaptchaService(repository, generator, enabled=False)

    challenge = await service.issue()

    assert challenge is None
    assert generator.calls == 0
    assert repository.saved == {}


# --- 验答案 -----------------------------------------------------------------


async def test_verifying_the_right_answer_passes(
    service: CaptchaService, generator: StubCaptchaGenerator
) -> None:
    challenge = await service.issue()
    assert challenge is not None

    await service.verify(challenge.challenge_id, generator.code)


async def test_a_captcha_cannot_be_verified_twice(
    service: CaptchaService, generator: StubCaptchaGenerator
) -> None:
    # 回归测试：取出即作废。留着的话同一张图可以被反复提交试答案
    challenge = await service.issue()
    assert challenge is not None
    await service.verify(challenge.challenge_id, generator.code)

    with pytest.raises(CaptchaExpired):
        await service.verify(challenge.challenge_id, generator.code)


async def test_a_wrong_answer_also_burns_the_captcha(
    service: CaptchaService, repository: InMemoryCaptchaRepository
) -> None:
    # 答错之后必须换一张新的，否则就是无限次重试
    challenge = await service.issue()
    assert challenge is not None

    with pytest.raises(CaptchaMismatch):
        await service.verify(challenge.challenge_id, "WRONG")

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
