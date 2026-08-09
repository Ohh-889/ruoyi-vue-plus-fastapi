"""装配的冒烟测试，只把 redis 换成 fakeredis，画图和存储都走真实实现。

api/v1/test_routes.py 把整个 service 换成了替身，验不到装配本身：api/deps.py 少接一根线、
或者 GETDEL 忘了登记进 KEY_SPEC，那边照样全绿。
"""

from __future__ import annotations

import base64
from collections.abc import Iterator

import pytest
from fakeredis import FakeAsyncRedis, FakeServer
from fastapi.testclient import TestClient

from app.infra.redis import get_redis_client
from app.main import app
from app.modules.captcha.api.deps import get_captcha_repository
from app.modules.captcha.service import CaptchaService
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis
from tests.modules.captcha.conftest import StubCaptchaGenerator

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
def wired_client(client: TestClient) -> Iterator[tuple[TestClient, FakeServer]]:
    server = FakeServer()
    app.dependency_overrides[get_redis_client] = lambda: FakePrefixedRedis(
        server=server, key_prefix=PREFIX, decode_responses=True
    )
    yield client, server
    app.dependency_overrides.clear()


def test_the_real_chain_produces_a_png_and_a_usable_id(
    wired_client: tuple[TestClient, FakeServer], v1_prefix: str
) -> None:
    client, _ = wired_client

    response = client.get(f"{v1_prefix}/auth/code")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["captcha_enabled"] is True
    assert base64.b64decode(data["img"]).startswith(_PNG_MAGIC)
    assert len(data["uuid"]) == 32


async def test_an_issued_captcha_can_be_verified_through_the_real_repository(
    wired_client: tuple[TestClient, FakeServer], v1_prefix: str
) -> None:
    # 出题走 HTTP，验答案走 auth 将来会调的那个方法，两边落在同一个 redis 上才算通。
    # 直接读答案是测试特权，替代的是"用户看着图填进来"这一步。
    client, server = wired_client
    uuid = client.get(f"{v1_prefix}/auth/code").json()["data"]["uuid"]

    raw = FakeAsyncRedis(server=server, decode_responses=True)
    answer = await raw.get(f"{PREFIX}:global:captcha:{uuid}")
    await raw.aclose()
    assert answer is not None

    # 客户端不能跨事件循环复用，这里为校验重新建一个连到同一个 server 的
    repository = get_captcha_repository(
        FakePrefixedRedis(server=server, key_prefix=PREFIX, decode_responses=True)
    )
    # 校验路径用不到生成器，给个不会被调用的替身，比传 None 诚实
    service = CaptchaService(repository, StubCaptchaGenerator(), enabled=True)

    await service.verify(uuid, answer)
