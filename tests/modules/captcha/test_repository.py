"""存储测试：用 fakeredis，不依赖真实 redis 进程。"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fakeredis import FakeAsyncRedis

from app.modules.captcha.repository import CaptchaRepository
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis

TTL = timedelta(minutes=2)


@pytest.fixture
def repository(redis: FakePrefixedRedis) -> CaptchaRepository:
    return CaptchaRepository(redis, ttl=TTL)


async def test_a_saved_answer_can_be_taken_back(repository: CaptchaRepository) -> None:
    await repository.save("abc", "AB12")

    assert await repository.take("abc") == "AB12"


async def test_taking_an_answer_consumes_it(repository: CaptchaRepository) -> None:
    # 回归测试：GETDEL 而不是 GET，同一张验证码不能被验第二次
    await repository.save("abc", "AB12")

    assert await repository.take("abc") == "AB12"
    assert await repository.take("abc") is None


async def test_taking_an_unknown_id_returns_none(repository: CaptchaRepository) -> None:
    assert await repository.take("never-saved") is None


async def test_the_answer_expires_on_its_own(
    repository: CaptchaRepository, raw: FakeAsyncRedis
) -> None:
    # 过期交给 redis，所以要确认 TTL 真的设上了
    await repository.save("abc", "AB12")

    assert 0 < await raw.ttl(f"{PREFIX}:global:captcha:abc") <= TTL.total_seconds()


async def test_answers_live_under_their_own_namespace(
    repository: CaptchaRepository, raw: FakeAsyncRedis
) -> None:
    # 全局前缀 + captcha 命名空间，运维才能单独看到/清掉这批 key
    await repository.save("abc", "AB12")

    assert await raw.keys("*") == [f"{PREFIX}:global:captcha:abc"]
