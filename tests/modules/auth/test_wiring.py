"""装配的冒烟测试：真的走一遍 HTTP → auth → user/tenant/captcha/client → sqlite + fakeredis。

test_router.py 和 test_service.py 都把依赖换成了替身，验不到装配本身：dependencies.py 少接
一根线、验证码的开关和答案存储对不上，那边照样全绿。
"""

from __future__ import annotations

import re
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

from app.config import get_settings
from app.core.security import hash_password, verify_password
from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base, session_scope
from app.infra.mail import MailConfig, Mailer, get_mailer
from app.infra.redis import get_redis_client
from app.main import app
from app.modules.client.models import Client
from app.modules.tenant.models import Tenant
from app.modules.user.models import User
from tests.encrypted_client import post_encrypted
from tests.infra.mail.conftest import RecordingTransport
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis

from .conftest import ALICE_EMAIL, PC_CLIENT_ID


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
def transport() -> RecordingTransport:
    return RecordingTransport()


@pytest.fixture
def wired_client(
    client: TestClient,
    db_path: Path,
    redis_server: FakeServer,
    transport: RecordingTransport,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[TestClient]:
    monkeypatch.setenv("REGISTER_ENABLED", "true")
    # 开着才验得到租户下拉框那条链路，关掉时用例根本不查库
    monkeypatch.setenv("TENANT_ENABLED", "true")
    get_settings.cache_clear()

    # 邮件走真正的 Mailer（拼信、异常翻译都在里面），只把 SMTP 那一段换掉
    mail_config = MailConfig(host="smtp.example.com", port=465, from_addr="no-reply@example.com")
    app.dependency_overrides[get_mailer] = lambda: Mailer(mail_config, transport=transport)

    # NullPool：连接不进池，就不会有连接活到事件循环结束之后
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[session_scope] = override_session
    # redis 客户端不能跨事件循环复用，每次要的时候现建一个连到同一个 server 的
    app.dependency_overrides[get_redis_client] = lambda: FakePrefixedRedis(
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
    answer = await raw.get(f"{PREFIX}:global:captcha:{uuid}")
    await raw.aclose()

    assert answer is not None, f"验证码答案没落在 {PREFIX}:global:captcha:{uuid} 上"
    return {"uuid": uuid, "code": answer}


def post_register(client: TestClient, v1_prefix: str, **body: object) -> Response:
    return post_encrypted(client, f"{v1_prefix}/auth/register", body)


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


def an_account(**overrides: object) -> User:
    fields: dict[str, object] = {
        "tenant_id": DEFAULT_TENANT_ID,
        "username": "alice",
        "nickname": "爱丽丝",
        "password": hash_password("s3cret"),
    }
    return User(**(fields | overrides))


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


# --- 邮箱验证码登录 -----------------------------------------------------------


def an_email_client() -> Client:
    """种子数据里的 PC 端只开了 password,social。邮箱登录要在那一列上加 email。"""
    return a_client(grant_type="password,email")


def mailed_code(transport: RecordingTransport) -> str:
    body = transport.last_message.get_body(preferencelist=("plain",))
    assert body is not None
    found = re.search(r"\d{6}", str(body.get_content()))

    assert found is not None, "信里没有验证码"
    return found.group()


def request_email_code(client: TestClient, v1_prefix: str, **body: object) -> Response:
    return client.post(f"{v1_prefix}/auth/email/code", json={"email": ALICE_EMAIL, **body})


def post_email_login(client: TestClient, v1_prefix: str, code: str) -> Response:
    return post_encrypted(
        client,
        f"{v1_prefix}/auth/login",
        {
            "email": ALICE_EMAIL,
            "emailCode": code,
            "clientId": PC_CLIENT_ID,
            "grantType": "email",
        },
    )


def test_the_real_chain_mails_a_code_and_takes_it_back(
    wired_client: TestClient, v1_prefix: str, db_path: Path, transport: RecordingTransport
) -> None:
    """发码和验码分属两个请求，中间只靠 redis 传递，装错线这里就断。"""
    seed(db_path, an_email_client(), an_account(email=ALICE_EMAIL))

    assert request_email_code(wired_client, v1_prefix).status_code == 200

    response = post_email_login(wired_client, v1_prefix, mailed_code(transport))

    assert response.status_code == 200, response.text
    assert response.json()["data"]["token"]


def test_an_unregistered_address_gets_no_mail(
    wired_client: TestClient, v1_prefix: str, db_path: Path, transport: RecordingTransport
) -> None:
    seed(db_path, a_client(), an_account())

    response = request_email_code(wired_client, v1_prefix)

    assert response.status_code == 200
    assert transport.sent == []


def test_a_second_request_within_the_cooldown_is_refused(
    wired_client: TestClient, v1_prefix: str, db_path: Path, transport: RecordingTransport
) -> None:
    seed(db_path, an_email_client(), an_account(email=ALICE_EMAIL))
    request_email_code(wired_client, v1_prefix)

    response = request_email_code(wired_client, v1_prefix)

    assert response.status_code == 429
    assert len(transport.sent) == 1


def test_a_code_cannot_be_used_twice(
    wired_client: TestClient, v1_prefix: str, db_path: Path, transport: RecordingTransport
) -> None:
    seed(db_path, an_email_client(), an_account(email=ALICE_EMAIL))
    request_email_code(wired_client, v1_prefix)
    code = mailed_code(transport)
    post_email_login(wired_client, v1_prefix, code)

    response = post_email_login(wired_client, v1_prefix, code)

    assert response.status_code == 400


def test_a_client_that_did_not_open_email_login_gets_no_code_accepted(
    wired_client: TestClient, v1_prefix: str, db_path: Path, transport: RecordingTransport
) -> None:
    """种子数据里的 PC 端只开了 password,social：码发得出去，但换不到令牌。"""
    seed(db_path, a_client(), an_account(email=ALICE_EMAIL))
    request_email_code(wired_client, v1_prefix)

    response = post_email_login(wired_client, v1_prefix, mailed_code(transport))

    assert response.status_code == 400
    assert response.json()["msg"] == "客户端认证类型异常"


# --- 登录页的租户下拉框 -------------------------------------------------------


def test_the_real_chain_narrows_the_tenant_list_down_to_the_domain(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    """种子数据里的 000000 没配域名，按域名筛之后只该剩下 000001。"""
    seed(db_path, Tenant(tenant_id="000001", company_name="分公司", domain="branch.example.com"))

    response = wired_client.get(
        f"{v1_prefix}/auth/tenant/list",
        headers={"Referer": "http://branch.example.com:5173/login"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["data"] == {
        "tenantEnabled": True,
        "voList": [{"tenantId": "000001", "companyName": "分公司", "domain": "branch.example.com"}],
    }


def test_an_unbound_domain_falls_back_to_every_tenant(
    wired_client: TestClient, v1_prefix: str, db_path: Path
) -> None:
    seed(db_path, Tenant(tenant_id="000001", company_name="分公司", domain="branch.example.com"))

    response = wired_client.get(f"{v1_prefix}/auth/tenant/list")

    assert [row["tenantId"] for row in response.json()["data"]["voList"]] == ["000000", "000001"]
