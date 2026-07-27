"""真实装配的冒烟测试：**只**把 redis 换成 fakeredis，画图和存储都走真实实现。

`test_router.py` 把整个 service 换成了带替身的版本，所以它验的是 HTTP 契约，验不到装配
本身——`dependencies.py` 少接一根线、或者 `GETDEL` 忘了登记进 `KEY_SPEC`（那会抛
`UnmappedCommandError`），那些测试照样全绿。这个用例就是为了守住那条真实链路。
"""

from __future__ import annotations

import base64
from collections.abc import Iterator

import pytest
from fakeredis import FakeAsyncRedis, FakeServer
from fastapi.testclient import TestClient

from app.api.deps import get_redis
from app.main import app
from app.modules.captcha.dependencies import get_captcha_repository
from app.modules.captcha.service import CaptchaService
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis
from tests.modules.captcha.conftest import StubCaptchaGenerator

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
def wired_client(client: TestClient) -> Iterator[tuple[TestClient, FakeServer]]:
    server = FakeServer()
    app.dependency_overrides[get_redis] = lambda: FakePrefixedRedis(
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
    # 出题走 HTTP，验答案走 auth 将来会调的那个方法——两边落在同一个 redis 上才算真的通了。
    # 直接读答案只有测试被允许，它替代的是"用户看着图填进来"这一步。
    client, server = wired_client
    uuid = client.get(f"{v1_prefix}/auth/code").json()["data"]["uuid"]

    raw = FakeAsyncRedis(server=server, decode_responses=True)
    answer = await raw.get(f"{PREFIX}:captcha:{uuid}")
    await raw.aclose()
    assert answer is not None

    # 客户端不能跨事件循环复用，这里为校验重新建一个连到同一个 server 的
    repository = get_captcha_repository(
        FakePrefixedRedis(server=server, key_prefix=PREFIX, decode_responses=True)
    )
    # 校验路径用不到生成器，给个不会被调用的替身，比传 None 诚实
    service = CaptchaService(repository, StubCaptchaGenerator(), enabled=True)

    await service.verify(uuid, answer)
