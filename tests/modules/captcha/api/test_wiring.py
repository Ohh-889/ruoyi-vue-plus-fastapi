"""真实装配的冒烟测试：**只**把 redis 换成 fakeredis，画图和存储都走真实实现。

`test_routes.py` 把工厂和存储都换成了替身，所以它验的是 HTTP 契约，验不到装配本身——
`api/v1/deps.py` 少接一根线、或者 `GETDEL` 忘了登记进 `KEY_SPEC`（那会抛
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
from app.modules.captcha.api.v1.deps import get_captcha_store
from app.modules.captcha.application import commands
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis


@pytest.fixture
def wired_client(client: TestClient) -> Iterator[tuple[TestClient, FakeServer]]:
    server = FakeServer()
    redis = FakePrefixedRedis(server=server, key_prefix=PREFIX, decode_responses=True)
    app.dependency_overrides[get_redis] = lambda: redis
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
    assert base64.b64decode(data["img"]).startswith(b"\x89PNG\r\n\x1a\n")
    assert len(data["uuid"]) == 32


async def test_the_issued_answer_can_be_verified_through_the_real_store(
    wired_client: tuple[TestClient, FakeServer], v1_prefix: str
) -> None:
    # 出题走 HTTP，验答案走 auth 将来调的那个用例函数——两边共用同一个 redis 才算真的通了。
    # 只有测试才被允许直接读答案：它是"用户看图填出来的东西"的替身。
    client, server = wired_client
    uuid = client.get(f"{v1_prefix}/auth/code").json()["data"]["uuid"]
    raw = FakeAsyncRedis(server=server, decode_responses=True)
    answer = await raw.get(f"{PREFIX}:captcha:{uuid}")
    await raw.aclose()

    assert answer is not None
    store = get_captcha_store(
        FakePrefixedRedis(server=server, key_prefix=PREFIX, decode_responses=True)
    )
    await commands.verify_captcha(uuid, answer, store=store)
