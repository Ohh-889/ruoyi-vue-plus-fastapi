"""令牌仓储的测试，跑在 fakeredis 上。

这里验的是存储本身的三件事：key 长什么样、TTL 是怎么定的、取出即作废。用例编排在
test_login.py。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fakeredis import FakeAsyncRedis

from app.modules.auth.repository import TokenRepository
from app.modules.auth.session import AuthSession, RefreshRecord
from tests.infra.redis.conftest import PREFIX

ACCESS_DIGEST = "a" * 64
REFRESH_DIGEST = "r" * 64


def a_session(expires_in: timedelta = timedelta(minutes=30)) -> AuthSession:
    now = datetime.now(UTC)
    return AuthSession(
        user_id=42,
        tenant_id="000000",
        username="alice",
        nickname="爱丽丝",
        issued_at=now,
        expires_at=now + expires_in,
        refresh_digest=REFRESH_DIGEST,
    )


def a_record() -> RefreshRecord:
    return RefreshRecord(user_id=42, tenant_id="000000", access_digest=ACCESS_DIGEST)


async def save(tokens: TokenRepository, session: AuthSession | None = None) -> AuthSession:
    saved = session if session is not None else a_session()
    await tokens.save(
        access_digest=ACCESS_DIGEST,
        session=saved,
        refresh_digest=REFRESH_DIGEST,
        record=a_record(),
    )
    return saved


async def test_a_saved_session_reads_back_whole(tokens: TokenRepository) -> None:
    saved = await save(tokens)

    loaded = await tokens.load(ACCESS_DIGEST)

    assert loaded == saved


async def test_an_unknown_digest_reads_as_none(tokens: TokenRepository) -> None:
    assert await tokens.load(ACCESS_DIGEST) is None
    assert await tokens.take_refresh(REFRESH_DIGEST) is None


async def test_the_keys_carry_the_global_prefix(
    tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    await save(tokens)

    keys = sorted(await raw.keys("*"))

    assert keys == [
        f"{PREFIX}:auth:refresh:{REFRESH_DIGEST}",
        f"{PREFIX}:auth:token:{ACCESS_DIGEST}",
    ]


async def test_the_access_key_outlives_its_own_validity(
    tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    """key 按刷新令牌的时长过期。它跟着访问令牌一起消失的话，"过期了"和"没这张令牌"在读
    的时候就完全一样，而前端要按这两种分岔（9999 去续签、8888 跳登录页）。
    """
    await save(tokens, a_session(expires_in=timedelta(minutes=30)))

    ttl = await raw.ttl(f"{PREFIX}:auth:token:{ACCESS_DIGEST}")

    assert ttl > timedelta(days=6).total_seconds()


async def test_an_expired_session_is_still_readable(tokens: TokenRepository) -> None:
    """能读出来，且自己知道过期了。上层据此报"登录已过期"而不是"不认识这张令牌"。"""
    await save(tokens, a_session(expires_in=timedelta(seconds=-1)))

    loaded = await tokens.load(ACCESS_DIGEST)

    assert loaded is not None
    assert loaded.is_expired(datetime.now(UTC))


async def test_taking_a_session_invalidates_it(tokens: TokenRepository) -> None:
    await save(tokens)

    assert await tokens.take(ACCESS_DIGEST) is not None
    assert await tokens.load(ACCESS_DIGEST) is None


async def test_taking_a_refresh_record_invalidates_it(tokens: TokenRepository) -> None:
    """一张刷新令牌只能用一次，靠 GETDEL 保证。写成 GET + DEL 时并发的两个请求会双双读到。"""
    await save(tokens)

    assert await tokens.take_refresh(REFRESH_DIGEST) == a_record()
    assert await tokens.take_refresh(REFRESH_DIGEST) is None


async def test_deleting_something_that_is_already_gone_is_fine(
    tokens: TokenRepository,
) -> None:
    """续签和登出都会删已经没了的那一张，这条路必须走得通。"""
    await tokens.rotate_access(ACCESS_DIGEST)
    await tokens.delete_refresh(REFRESH_DIGEST)


async def test_rotating_an_access_token_invalidates_it_but_leaves_a_tombstone(
    tokens: TokenRepository,
) -> None:
    """墓碑是"被换掉"和"被登出"唯一的区别，两者在会话记录上都表现为查不到。"""
    await save(tokens)

    await tokens.rotate_access(ACCESS_DIGEST)

    assert await tokens.load(ACCESS_DIGEST) is None
    assert await tokens.was_rotated(ACCESS_DIGEST) is True


async def test_a_token_that_was_never_rotated_leaves_no_tombstone(
    tokens: TokenRepository,
) -> None:
    await save(tokens)

    assert await tokens.was_rotated(ACCESS_DIGEST) is False
