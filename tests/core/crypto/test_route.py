import json
from collections.abc import AsyncIterator, Iterator, Sequence

import pytest
from fastapi import APIRouter, FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.exception_handlers import register_exception_handlers
from app.config import get_settings
from app.core.crypto import CryptoRoute, api_encrypt, seal, unseal
from app.core.operlog import (
    BusinessType,
    OperLogEvent,
    OperLogRecorder,
    OperLogRoute,
    oper_log,
    set_recorder,
)
from tests.crypto_keys import KeyPair, generate_key_pair

HEADER = "X-Encrypt-Key"


@pytest.fixture(scope="module")
def client_keys() -> KeyPair:
    """客户端那对密钥：服务端用它的公钥加密响应，客户端用私钥解。"""
    return generate_key_pair()


@pytest.fixture
def configured(
    monkeypatch: pytest.MonkeyPatch, key_pair: KeyPair, client_keys: KeyPair
) -> Iterator[None]:
    """把密钥灌进配置。

    路由是在构造时读配置的，所以必须先设好环境变量再建 app；退出时把缓存清掉，
    否则后面的用例会读到这里的密钥。
    """
    monkeypatch.setenv("API_CRYPTO_HEADER", HEADER)
    monkeypatch.setenv("API_CRYPTO_PRIVATE_KEY", key_pair.private_pem.replace("\n", "\\n"))
    monkeypatch.setenv("API_CRYPTO_PUBLIC_KEY", client_keys.public_pem.replace("\n", "\\n"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def build_app() -> FastAPI:
    router = APIRouter(route_class=CryptoRoute)

    @router.post("/login")
    @api_encrypt()
    async def login(payload: dict) -> dict:
        return {"username": payload["username"], "token": "t-1"}

    @router.post("/secret")
    @api_encrypt(response=True)
    async def secret(payload: dict) -> dict:
        return {"echo": payload}

    @router.post("/plain")
    async def plain(payload: dict) -> dict:
        return {"echo": payload}

    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(router)
    return app


@pytest.fixture
async def client(configured: None) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=build_app())
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client


def encrypted(payload: dict, key_pair: KeyPair) -> tuple[dict[str, str], bytes]:
    sealed_key, body = seal(json.dumps(payload).encode(), key_pair.public)
    return {HEADER: sealed_key, "content-type": "text/plain"}, body


async def test_encrypted_request_reaches_the_endpoint(
    client: AsyncClient, key_pair: KeyPair
) -> None:
    headers, body = encrypted({"username": "admin", "password": "p"}, key_pair)

    response = await client.post("/login", headers=headers, content=body)

    assert response.status_code == 200
    assert response.json() == {"username": "admin", "token": "t-1"}


async def test_response_is_plaintext_unless_declared(
    client: AsyncClient, key_pair: KeyPair
) -> None:
    """默认只保护请求。返回值加密会让线上抓包排查失去手段，要按接口单独开。"""
    headers, body = encrypted({"username": "admin"}, key_pair)

    response = await client.post("/login", headers=headers, content=body)

    assert HEADER not in response.headers


async def test_declared_response_is_encrypted(
    client: AsyncClient, key_pair: KeyPair, client_keys: KeyPair
) -> None:
    headers, body = encrypted({"id": 7}, key_pair)

    response = await client.post("/secret", headers=headers, content=body)

    assert response.status_code == 200
    plaintext = unseal(response.headers[HEADER], response.content, client_keys.private)
    assert json.loads(plaintext) == {"echo": {"id": 7}}


async def test_request_without_key_header_is_rejected(client: AsyncClient) -> None:
    """标了注解就不再接受明文，这是这个注解唯一的作用。"""
    response = await client.post("/login", json={"username": "admin"})

    assert response.status_code == 400
    assert response.json()["msg"] == "该接口要求加密传输"


async def test_tampered_body_is_rejected(client: AsyncClient, key_pair: KeyPair) -> None:
    headers, body = encrypted({"username": "admin"}, key_pair)

    response = await client.post("/login", headers=headers, content=body[:-4] + b"AAAA")

    assert response.status_code == 400
    assert response.json()["msg"] == "请求内容解密失败"


async def test_body_sealed_for_another_key_is_rejected(client: AsyncClient) -> None:
    headers, body = encrypted({"username": "admin"}, generate_key_pair())

    response = await client.post("/login", headers=headers, content=body)

    assert response.status_code == 400


async def test_unmarked_endpoint_ignores_the_header(client: AsyncClient, key_pair: KeyPair) -> None:
    """没标注解的接口不参与，带上密钥头也不会被切换成密文解析。

    RuoYi 的全局 filter 在这里的行为相反，任何 PUT/POST 带上头都会走解密。
    """
    sealed_key, _ = seal(b"{}", key_pair.public)

    response = await client.post("/plain", headers={HEADER: sealed_key}, json={"a": 1})

    assert response.status_code == 200
    assert response.json() == {"echo": {"a": 1}}


def test_missing_private_key_fails_at_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    """配置缺失要在启动时炸，不能让接口安静地收明文。"""
    monkeypatch.setenv("API_CRYPTO_PRIVATE_KEY", "")
    get_settings.cache_clear()

    with pytest.raises(RuntimeError, match="API_CRYPTO_PRIVATE_KEY"):
        build_app()

    get_settings.cache_clear()


def test_missing_public_key_fails_at_startup(
    monkeypatch: pytest.MonkeyPatch, key_pair: KeyPair
) -> None:
    monkeypatch.setenv("API_CRYPTO_PRIVATE_KEY", key_pair.private_pem.replace("\n", "\\n"))
    monkeypatch.setenv("API_CRYPTO_PUBLIC_KEY", "")
    get_settings.cache_clear()

    router = APIRouter(route_class=CryptoRoute)

    with pytest.raises(RuntimeError, match="API_CRYPTO_PUBLIC_KEY"):

        @router.post("/secret")
        @api_encrypt(response=True)
        async def secret() -> dict:
            return {}

    get_settings.cache_clear()


class CollectingSink:
    def __init__(self) -> None:
        self.events: list[OperLogEvent] = []

    async def write(self, events: Sequence[OperLogEvent]) -> None:
        self.events.extend(events)


async def test_stacks_with_oper_log_route(configured: None, key_pair: KeyPair) -> None:
    """两个 Route 靠继承叠加，CryptoRoute 在外层，操作日志记到的是解密后的明文。

    顺序反了审计日志里存的就是一段 base64，等于没记。
    """

    class SecureRoute(CryptoRoute, OperLogRoute):
        pass

    router = APIRouter(route_class=SecureRoute)

    @router.post("/login")
    @api_encrypt()
    @oper_log("认证", business_type=BusinessType.OTHER)
    async def login(payload: dict) -> dict:
        return {"ok": True}

    app = FastAPI()
    app.include_router(router)

    sink = CollectingSink()
    recorder = OperLogRecorder(sink)
    set_recorder(recorder)
    try:
        headers, body = encrypted({"username": "admin", "password": "p"}, key_pair)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as async_client:
            await async_client.post("/login", headers=headers, content=body)
        await recorder.aclose()
    finally:
        set_recorder(None)

    param = json.loads(sink.events[0].oper_param or "")
    assert param["body"]["username"] == "admin"
    assert param["body"]["password"] == "***"
