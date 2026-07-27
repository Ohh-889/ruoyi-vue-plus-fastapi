"""用例测试：用内存替身，不连 redis、不画图。"""

from __future__ import annotations

import pytest

from app.modules.captcha.application import commands
from app.modules.captcha.domain.exceptions import CaptchaExpired, CaptchaMismatch
from tests.modules.captcha.conftest import InMemoryCaptchaStore, StubCaptchaFactory


async def test_issuing_returns_the_image_and_stores_the_answer(
    factory: StubCaptchaFactory, store: InMemoryCaptchaStore
) -> None:
    view = await commands.issue_captcha(factory=factory, store=store, enabled=True)

    assert view.enabled
    assert view.image_base64 == factory.image
    assert view.challenge_id is not None
    # 答案存的是同一个 challenge_id，登录时才取得回来
    assert store.saved[view.challenge_id] == factory.code


async def test_the_answer_never_leaves_through_the_view(
    factory: StubCaptchaFactory, store: InMemoryCaptchaStore
) -> None:
    view = await commands.issue_captcha(factory=factory, store=store, enabled=True)

    assert factory.code not in str(view)


async def test_two_issues_get_different_ids(
    factory: StubCaptchaFactory, store: InMemoryCaptchaStore
) -> None:
    first = await commands.issue_captcha(factory=factory, store=store, enabled=True)
    second = await commands.issue_captcha(factory=factory, store=store, enabled=True)

    assert first.challenge_id != second.challenge_id


async def test_a_disabled_captcha_draws_nothing_and_touches_no_storage(
    factory: StubCaptchaFactory, store: InMemoryCaptchaStore
) -> None:
    view = await commands.issue_captcha(factory=factory, store=store, enabled=False)

    assert not view.enabled
    assert view.challenge_id is None
    assert view.image_base64 is None
    assert factory.calls == 0
    assert store.saved == {}


async def test_verifying_the_right_answer_passes(
    factory: StubCaptchaFactory, store: InMemoryCaptchaStore
) -> None:
    view = await commands.issue_captcha(factory=factory, store=store, enabled=True)
    assert view.challenge_id is not None

    await commands.verify_captcha(view.challenge_id, factory.code, store=store)


async def test_a_captcha_cannot_be_verified_twice(
    factory: StubCaptchaFactory, store: InMemoryCaptchaStore
) -> None:
    # 回归测试：取出即作废。留着的话同一张图可以被反复提交试答案
    view = await commands.issue_captcha(factory=factory, store=store, enabled=True)
    assert view.challenge_id is not None
    await commands.verify_captcha(view.challenge_id, factory.code, store=store)

    with pytest.raises(CaptchaExpired):
        await commands.verify_captcha(view.challenge_id, factory.code, store=store)


async def test_a_wrong_answer_also_burns_the_captcha(
    factory: StubCaptchaFactory, store: InMemoryCaptchaStore
) -> None:
    # 答错之后必须换一张新的，否则就是无限次重试
    view = await commands.issue_captcha(factory=factory, store=store, enabled=True)
    assert view.challenge_id is not None

    with pytest.raises(CaptchaMismatch):
        await commands.verify_captcha(view.challenge_id, "WRONG", store=store)

    assert store.saved == {}


async def test_verifying_an_unknown_id_reports_expiry(store: InMemoryCaptchaStore) -> None:
    with pytest.raises(CaptchaExpired):
        await commands.verify_captcha("does-not-exist", "AB12", store=store)
