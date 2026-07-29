"""装配的冒烟测试：真的走一遍 HTTP → auth → user/tenant/captcha/client → sqlite + fakeredis。

test_router.py 和 test_service.py 都把依赖换成了替身，验不到装配本身：dependencies.py 少接
一根线、验证码的开关和答案存储对不上，那边照样全绿。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from fakeredis import FakeAsyncRedis, FakeServer
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import create_engine, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.api.deps import get_redis
from app.config import get_settings
from app.core.security import hash_password, verify_password
from app.infra.db import Base, session_scope
from app.infra.db.tenant import DEFAULT_TENANT_ID
from app.main import app
from app.modules.client.models import Client
from app.modules.tenant.models import Tenant
from app.modules.user.models import User
from tests.encrypted_client import post_encrypted
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis

from .conftest import PC_CLIENT_ID


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """文件库而不是 :memory:。

    请求跑在 TestClient 自己的事件循环里，内存库的连接一还回去数据就没了，也没法从外面读
    出来断言。建表用同步引擎，免得在两个事件循环之间传连接。
    """
    path = tmp_path / "wiring.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Tenant(tenant_id=DEFAULT_TENANT_ID))
        session.commit()
    engine.dispose()
    return path


@pytest.fixture
def redis_server() -> FakeServer:
    return FakeServer()


@pytest.fixture
def wired_client(
    client: TestClient,
    db_path: Path,
    redis_server: FakeServer,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[TestClient]:
    monkeypatch.setenv("REGISTER_ENABLED", "true")
    get_settings.cache_clear()

    # NullPool：连接不进池，就不会有连接活到事件循环结束之后
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[session_scope] = override_session
    # redis 客户端不能跨事件循环复用，每次要的时候现建一个连到同一个 server 的
    app.dependency_overrides[get_redis] = lambda: FakePrefixedRedis(
        server=redis_server, key_prefix=PREFIX, decode_responses=True
    )

    yield client

    app.dependency_overrides.clear()
    get_settings.cache_clear()


def users_in(db_path: Path) -> list[User]:
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        rows = list(session.scalars(select(User)).all())
    engine.dispose()
    return rows


async def solved_captcha(client: TestClient, v1_prefix: str, server: FakeServer) -> dict[str, str]:
    """出一张验证码并把答案读出来，替代的是"用户看着图填进来"这一步。"""
    uuid = client.get(f"{v1_prefix}/auth/code").json()["data"]["uuid"]

    raw = FakeAsyncRedis(server=server, decode_responses=True)
    answer = await raw.get(f"{PREFIX}:captcha:{uuid}")
    await raw.aclose()

    assert answer is not None, f"验证码答案没落在 {PREFIX}:captcha:{uuid} 上"
    return {"uuid": uuid, "code": answer}


def post_register(client: TestClient, v1_prefix: str, **body: object) -> Response:
    return client.post(f"{v1_prefix}/auth/register", json=body)


async def test_the_real_chain_writes_a_user_with_a_hashed_password(
    wired_client: TestClient, v1_prefix: str, db_path: Path, redis_server: FakeServer
) -> None:
    captcha = await solved_captcha(wired_client, v1_prefix, redis_server)

    response = post_register(
        wired_client, v1_prefix, username="alice", password="s3cret", **captcha
    )

    assert response.status_code == 201, response.text
    saved = users_in(db_path)
    assert [(user.tenant_id, user.username) for user in saved] == [(DEFAULT_TENANT_ID, "alice")]
    assert verify_password("s3cret", saved[0].password)
    assert response.json()["data"]["user_id"] == saved[0].id


async def test_a_wrong_captcha_leaves_no_user_behind(
    wired_client: TestClient, v1_prefix: str, db_path: Path, redis_server: FakeServer
) -> None:
    captcha = await solved_captcha(wired_client, v1_prefix, redis_server)

    response = post_register(
        wired_client,
        v1_prefix,
        username="alice",
        password="s3cret",
        uuid=captcha["uuid"],
        code="wrong",
    )

    assert response.status_code == 400
    assert users_in(db_path) == []


async def test_the_same_account_name_cannot_be_registered_twice(
    wired_client: TestClient, v1_prefix: str, db_path: Path, redis_server: FakeServer
) -> None:
    first = await solved_captcha(wired_client, v1_prefix, redis_server)
    post_register(wired_client, v1_prefix, username="alice", password="s3cret", **first)

    second = await solved_captcha(wired_client, v1_prefix, redis_server)
    response = post_register(
        wired_client, v1_prefix, username="alice", password="other-one", **second
    )

    assert response.status_code == 409
    assert len(users_in(db_path)) == 1


async def test_an_unknown_tenant_is_refused(
    wired_client: TestClient, v1_prefix: str, db_path: Path, redis_server: FakeServer
) -> None:
    captcha = await solved_captcha(wired_client, v1_prefix, redis_server)

    response = post_register(
        wired_client,
        v1_prefix,
        tenant_id="999999",
        username="alice",
        password="s3cret",
        **captcha,
    )

    assert response.status_code == 400
    assert users_in(db_path) == []


# --- 登录 -------------------------------------------------------------------


def seed(db_path: Path, *rows: object) -> None:
    engine = create_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        session.add_all(rows)
        session.commit()
    engine.dispose()


def a_client(**overrides: object) -> Client:
    fields: dict[str, object] = {"client_id": PC_CLIENT_ID, "grant_type": "password,social"}
    return Client(**(fields | overrides))


def an_account() -> User:
    return User(
        tenant_id=DEFAULT_TENANT_ID,
        username="alice",
        nickname="爱丽丝",
        password=hash_password("s3cret"),
    )


async def post_login(
    client: TestClient, v1_prefix: str, server: FakeServer, **body: object
) -> Response:
    captcha = await solved_captcha(client, v1_prefix, server)
    credentials: dict[str, object] = {
        "userName": "alice",
        "password": "s3cret",
        "clientId": PC_CLIENT_ID,
        "grantType": "password",
        **captcha,
    }
    return post_encrypted(client, f"{v1_prefix}/auth/login", {**credentials, **body})


async def test_the_real_chain_issues_tokens_for_a_registered_client(
    wired_client: TestClient, v1_prefix: str, db_path: Path, redis_server: FakeServer
) -> None:
    seed(db_path, a_client(), an_account())

    response = await post_login(wired_client, v1_prefix, redis_server)

    assert response.status_code == 200, response.text
    assert response.json()["data"]["token"]


async def test_an_unregistered_client_gets_no_token(
    wired_client: TestClient, v1_prefix: str, db_path: Path, redis_server: FakeServer
) -> None:
    """sys_client 里没有这一行，账号密码再对也登不进来。"""
    seed(db_path, an_account())

    response = await post_login(wired_client, v1_prefix, redis_server)

    assert response.status_code == 400
    assert response.json()["msg"] == "客户端认证类型异常"


async def test_a_client_that_did_not_open_password_login_gets_no_token(
    wired_client: TestClient, v1_prefix: str, db_path: Path, redis_server: FakeServer
) -> None:
    seed(db_path, a_client(grant_type="sms,social"), an_account())

    response = await post_login(wired_client, v1_prefix, redis_server)

    assert response.status_code == 400
