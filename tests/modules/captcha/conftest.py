"""验证码模块测试用的替身和 fixture。"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator

import pytest
from fakeredis import FakeAsyncRedis, FakeServer
from fastapi.testclient import TestClient

from app.main import app
from app.modules.captcha.dependencies import get_captcha_service
from app.modules.captcha.generator import CaptchaGenerator, GeneratedCaptcha
from app.modules.captcha.service import CaptchaService
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis


class InMemoryCaptchaRepository:
    """内存版存储。`take` 同样是取出即删——测试替身必须复刻真实语义，
    否则"验一次就作废"这条规则在测试里根本没被验证。

    **不继承 `CaptchaRepository`**：普通档没有 Protocol 端口（CLAUDE.md 2.3），替身靠鸭子
    类型顶上。代价是静态检查看不出它能不能替，收益是少一层只有一个实现的抽象——升到复杂档
    时这里就会变成实现 `domain/repositories.py` 的 Protocol。
    """

    def __init__(self) -> None:
        self.saved: dict[str, str] = {}

    async def save(self, challenge_id: str, code: str) -> None:
        self.saved[challenge_id] = code

    async def take(self, challenge_id: str) -> str | None:
        return self.saved.pop(challenge_id, None)


class StubCaptchaGenerator(CaptchaGenerator):
    """出固定的题，测试里断言答案就不用猜。

    继承基类而不是继承 `_ImageGenerator`：那一层会真的建 PIL 字体对象，测试不需要画图。
    """

    def __init__(self, code: str = "AB12", image: str = "ZmFrZS1wbmc=") -> None:
        self.code = code
        self.image = image
        self.calls = 0

    async def create(self) -> GeneratedCaptcha:
        self.calls += 1
        return GeneratedCaptcha(code=self.code, image_base64=self.image)


@pytest.fixture
def repository() -> InMemoryCaptchaRepository:
    return InMemoryCaptchaRepository()


@pytest.fixture
def generator() -> StubCaptchaGenerator:
    return StubCaptchaGenerator()


@pytest.fixture
def service(
    repository: InMemoryCaptchaRepository, generator: StubCaptchaGenerator
) -> CaptchaService:
    return CaptchaService(repository, generator, enabled=True)


@pytest.fixture
def disabled_service(
    repository: InMemoryCaptchaRepository, generator: StubCaptchaGenerator
) -> CaptchaService:
    return CaptchaService(repository, generator, enabled=False)


@pytest.fixture
def captcha_client(client: TestClient, service: CaptchaService) -> Iterator[TestClient]:
    """接口测试用的客户端：**不连 redis、不画图**——`dependencies.py` 把装配集中在一处
    换来的好处。"""
    app.dependency_overrides[get_captcha_service] = lambda: service
    yield client
    app.dependency_overrides.clear()


@pytest.fixture
def disabled_captcha_client(
    client: TestClient, disabled_service: CaptchaService
) -> Iterator[TestClient]:
    app.dependency_overrides[get_captcha_service] = lambda: disabled_service
    yield client
    app.dependency_overrides.clear()


@pytest.fixture
def server() -> FakeServer:
    return FakeServer()


@pytest.fixture
async def redis(server: FakeServer) -> AsyncIterator[FakePrefixedRedis]:
    client = FakePrefixedRedis(server=server, key_prefix=PREFIX, decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
async def raw(server: FakeServer) -> AsyncIterator[FakeAsyncRedis]:
    """连同一个 fakeredis 的裸客户端，用来断言真实落库的 key。"""
    client = FakeAsyncRedis(server=server, decode_responses=True)
    yield client
    await client.aclose()
