"""令牌仓储的测试，跑在 fakeredis 上。

这里验的是存储本身：key 长什么样、TTL 是怎么定的、取出即作废，以及在线设备索引怎么维护。
用例编排在 test_login.py。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fakeredis import FakeAsyncRedis

from app.modules.auth.repository import TokenRepository
from app.modules.auth.session import AuthSession, DeviceSession, RefreshRecord
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis

ACCESS_DIGEST = "a" * 64
REFRESH_DIGEST = "r" * 64
SID = "pc-device"
USER_ID = 42
TENANT_ID = "000000"

# 这条会话最长能活多久，登录时由签发它的那个端决定（`sys_client.timeout`）。仓储不再自己
# 读配置，所以每次签发都要给。和 `tokens` 那个 fixture 的兜底值一致。
SESSION_TTL = timedelta(days=7)


def a_session(
    expires_in: timedelta = timedelta(minutes=30),
    *,
    sid: str = SID,
    refresh_digest: str = REFRESH_DIGEST,
) -> AuthSession:
    now = datetime.now(UTC)
    return AuthSession(
        user_id=USER_ID,
        tenant_id=TENANT_ID,
        username="alice",
        nickname="爱丽丝",
        sid=sid,
        issued_at=now,
        expires_at=now + expires_in,
        refresh_digest=refresh_digest,
    )


def a_record(*, sid: str = SID, access_digest: str = ACCESS_DIGEST) -> RefreshRecord:
    return RefreshRecord(user_id=USER_ID, tenant_id=TENANT_ID, sid=sid, access_digest=access_digest)


def a_device(
    *,
    access_digest: str = ACCESS_DIGEST,
    refresh_digest: str = REFRESH_DIGEST,
    user_id: int = USER_ID,
    tenant_id: str = TENANT_ID,
    login_at: datetime | None = None,
    idle_timeout_seconds: int | None = None,
) -> DeviceSession:
    """默认不带闲置阈值（`None`），也就是加这个字段之前签发的老设备，按全局配置判。"""
    return DeviceSession(
        user_id=user_id,
        tenant_id=tenant_id,
        access_digest=access_digest,
        refresh_digest=refresh_digest,
        client_key="pc",
        device_type="pc",
        idle_timeout_seconds=idle_timeout_seconds,
        ip="10.0.0.1",
        browser="Chrome",
        os="Mac OS X",
        login_at=login_at if login_at is not None else datetime.now(UTC),
    )


async def save(tokens: TokenRepository, session: AuthSession | None = None) -> AuthSession:
    saved = session if session is not None else a_session()
    await tokens.save(sid=SID, session=saved, record=a_record(), device=a_device(), ttl=SESSION_TTL)
    return saved


async def save_device(
    tokens: TokenRepository,
    sid: str,
    *,
    user_id: int = USER_ID,
    tenant_id: str = TENANT_ID,
    login_at: datetime | None = None,
) -> None:
    """再开一台设备。摘要按 sid 派生，各台互不覆盖。"""
    access_digest, refresh_digest = f"a-{sid}", f"r-{sid}"
    await tokens.save(
        sid=sid,
        session=a_session(sid=sid, refresh_digest=refresh_digest),
        record=a_record(sid=sid, access_digest=access_digest),
        device=a_device(
            access_digest=access_digest,
            refresh_digest=refresh_digest,
            user_id=user_id,
            tenant_id=tenant_id,
            login_at=login_at,
        ),
        ttl=SESSION_TTL,
    )


IDLE_TIMEOUT = timedelta(minutes=15)


@pytest.fixture
def idle_tokens(redis: FakePrefixedRedis) -> TokenRepository:
    """配了闲置超时的仓储，和 `tokens` 共用同一个 fakeredis，可以互相看到对方写的数据。"""
    return TokenRepository(
        redis,
        refresh_ttl=timedelta(days=7),
        access_ttl=timedelta(minutes=30),
        idle_timeout=IDLE_TIMEOUT,
    )


async def go_idle(raw: FakeAsyncRedis, sid: str, *, minutes: int) -> None:
    """把最近活跃时间改成 minutes 分钟前。等真的过这么久没法测。"""
    stale = datetime.now(UTC) - timedelta(minutes=minutes)
    await raw.set(f"{PREFIX}:global:auth:seen:{sid}", stale.isoformat())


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
        f"{PREFIX}:global:auth:device:{SID}",
        f"{PREFIX}:global:auth:online:tenant:{TENANT_ID}",
        f"{PREFIX}:global:auth:online:user:{TENANT_ID}:{USER_ID}",
        f"{PREFIX}:global:auth:refresh:{REFRESH_DIGEST}",
        f"{PREFIX}:global:auth:seen:{SID}",
        f"{PREFIX}:global:auth:token:{ACCESS_DIGEST}",
    ]


async def test_the_access_key_outlives_its_own_validity(
    tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    """key 按刷新令牌的时长过期。它跟着访问令牌一起消失的话，"过期了"和"没这张令牌"在读
    的时候就完全一样，而前端要按这两种分岔（9999 去续签、8888 跳登录页）。
    """
    await save(tokens, a_session(expires_in=timedelta(minutes=30)))

    ttl = await raw.ttl(f"{PREFIX}:global:auth:token:{ACCESS_DIGEST}")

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


# --- 在线设备 ---------------------------------------------------------------


async def test_every_login_shows_up_as_its_own_device(tokens: TokenRepository) -> None:
    await save_device(tokens, "phone")
    await save_device(tokens, "pad")

    devices = await tokens.list_devices(TENANT_ID, USER_ID)

    assert [online.sid for online in devices] == ["pad", "phone"]


async def test_the_most_recent_login_comes_first(tokens: TokenRepository) -> None:
    """在线列表最近登录的排在前面，设备上限也靠这个顺序决定挤掉谁。"""
    now = datetime.now(UTC)
    await save_device(tokens, "old", login_at=now - timedelta(days=2))
    await save_device(tokens, "new", login_at=now)
    await save_device(tokens, "middle", login_at=now - timedelta(hours=1))

    devices = await tokens.list_devices(TENANT_ID, USER_ID)

    assert [online.sid for online in devices] == ["new", "middle", "old"]


async def test_the_tenant_index_sees_every_account(tokens: TokenRepository) -> None:
    """管理端那张列表是按租户读的，不是把每个账号查一遍。"""
    await save_device(tokens, "alice-pc")
    await save_device(tokens, "bob-pc", user_id=99)

    devices = await tokens.list_tenant_devices(TENANT_ID)

    assert sorted(online.sid for online in devices) == ["alice-pc", "bob-pc"]


async def test_revoking_takes_the_device_out_of_both_indexes(
    tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    """两份索引都得维护。漏掉租户那份，被踢的设备会一直挂在管理端的在线列表上。"""
    await save(tokens)

    await tokens.revoke(TENANT_ID, USER_ID, SID)

    assert await tokens.list_devices(TENANT_ID, USER_ID) == []
    assert await tokens.list_tenant_devices(TENANT_ID) == []
    assert await raw.zscore(f"{PREFIX}:global:auth:online:tenant:{TENANT_ID}", SID) is None


async def test_revoking_a_whole_account_leaves_the_others_online(
    tokens: TokenRepository,
) -> None:
    await save_device(tokens, "alice-pc")
    await save_device(tokens, "alice-phone")
    await save_device(tokens, "bob-pc", user_id=99)

    assert await tokens.revoke_all(TENANT_ID, USER_ID) == 2

    assert [online.sid for online in await tokens.list_tenant_devices(TENANT_ID)] == ["bob-pc"]


async def test_the_tenant_index_heals_itself_too(
    tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    await save_device(tokens, "alive")
    await save_device(tokens, "expired")
    await raw.delete(f"{PREFIX}:global:auth:device:expired")

    devices = await tokens.list_tenant_devices(TENANT_ID)

    assert [online.sid for online in devices] == ["alive"]
    assert await raw.zscore(f"{PREFIX}:global:auth:online:tenant:{TENANT_ID}", "expired") is None


async def test_a_device_whose_keys_expired_drops_out_of_the_index(
    tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    """设备 key 到点自己过期，sid 却还留在有序集合里。读到空值就顺手摘掉，不需要清理任务。"""
    await save_device(tokens, "phone")
    await save_device(tokens, "pad")
    await raw.delete(f"{PREFIX}:global:auth:device:phone")

    devices = await tokens.list_devices(TENANT_ID, USER_ID)

    assert [online.sid for online in devices] == ["pad"]
    assert await raw.zscore(f"{PREFIX}:global:auth:online:{TENANT_ID}:{USER_ID}", "phone") is None


async def test_revoking_a_device_kills_both_of_its_tokens(tokens: TokenRepository) -> None:
    """这就是"秒踢"：令牌本身没了，下一个请求查不到就是 401，不用每个请求多问一次。"""
    await save(tokens)

    assert await tokens.revoke(TENANT_ID, USER_ID, SID) is True

    assert await tokens.load(ACCESS_DIGEST) is None
    assert await tokens.take_refresh(REFRESH_DIGEST) is None
    assert await tokens.list_devices(TENANT_ID, USER_ID) == []


async def test_a_revoked_device_leaves_no_tombstone(tokens: TokenRepository) -> None:
    """被踢的人要跳登录页（8888）。留了墓碑他会拿到 9999，前端跑去续签，绕一圈才回到登录页。"""
    await save(tokens)

    await tokens.revoke(TENANT_ID, USER_ID, SID)

    assert await tokens.was_rotated(ACCESS_DIGEST) is False


async def test_revoking_a_device_that_is_already_gone_is_fine(tokens: TokenRepository) -> None:
    assert await tokens.revoke(TENANT_ID, USER_ID, "never-existed") is False


async def test_another_users_device_cannot_be_revoked(tokens: TokenRepository) -> None:
    """sid 是从请求里来的。不核对设备属于谁，任何人拿到别人的 sid 就能把别人踢下线。"""
    await save_device(tokens, "victim", user_id=99)

    assert await tokens.revoke(TENANT_ID, USER_ID, "victim") is False

    assert await tokens.load("a-victim") is not None


async def test_a_session_can_be_revoked_without_knowing_whose_it_is(
    tokens: TokenRepository,
) -> None:
    """管理端强退时手里只有全站列表上那个 sid，用户 id 得从设备记录里读出来。"""
    await save_device(tokens, "victim", user_id=99)

    assert await tokens.revoke_session(TENANT_ID, "victim") is True

    assert await tokens.load("a-victim") is None
    assert await tokens.list_devices(TENANT_ID, 99) == []
    assert await tokens.list_tenant_devices(TENANT_ID) == []


async def test_a_session_in_another_tenant_cannot_be_revoked(tokens: TokenRepository) -> None:
    """不核租户的话，管理员拿到别家的 sid 就能踢别家的人。"""
    await save_device(tokens, "outsider", tenant_id="999999")

    assert await tokens.revoke_session(TENANT_ID, "outsider") is False

    assert await tokens.load("a-outsider") is not None


async def test_revoking_a_session_that_is_already_gone_is_fine(tokens: TokenRepository) -> None:
    assert await tokens.revoke_session(TENANT_ID, "never-existed") is False


# --- 闲置超时 ---------------------------------------------------------------


async def test_an_idle_session_drops_off_the_device_list(
    tokens: TokenRepository, idle_tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    await save(tokens)
    await go_idle(raw, SID, minutes=20)

    devices = await idle_tokens.list_devices(TENANT_ID, USER_ID)

    assert devices == []


async def test_an_idle_session_is_really_revoked_not_just_hidden(
    tokens: TokenRepository, idle_tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    """只从列表里滤掉的话，列表说他下线了，他手里的刷新令牌还能换出一对新的。"""
    await save(tokens)
    await go_idle(raw, SID, minutes=20)

    await idle_tokens.list_devices(TENANT_ID, USER_ID)

    assert await tokens.load(ACCESS_DIGEST) is None
    assert await tokens.take_refresh(REFRESH_DIGEST) is None
    assert await tokens.load_device(SID) is None


async def test_a_session_that_moved_recently_stays(
    tokens: TokenRepository, idle_tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    await save(tokens)
    await go_idle(raw, SID, minutes=10)

    devices = await idle_tokens.list_devices(TENANT_ID, USER_ID)

    assert [online.sid for online in devices] == [SID]


async def test_without_the_setting_an_idle_session_stays_forever(
    tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    """默认不判闲置，会话一直有效到刷新令牌过期。开关关着时行为必须一点没变。"""
    await save(tokens)
    await go_idle(raw, SID, minutes=60 * 24 * 3)

    devices = await tokens.list_devices(TENANT_ID, USER_ID)

    assert [online.sid for online in devices] == [SID]


async def test_clearing_an_idle_session_drops_it_from_its_owners_index(
    tokens: TokenRepository, idle_tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    """全站列表上的一批设备属于不同账号，索引要按设备自己记的那个 user_id 摘。

    拿读列表的人当作主人的话，闲置会话只会从租户索引里消失，它自己那份用户索引里还留着。
    """
    await save_device(tokens, "mine")
    await save_device(tokens, "someone-else", user_id=99)
    await go_idle(raw, "someone-else", minutes=20)

    await idle_tokens.list_tenant_devices(TENANT_ID)

    victim_index = f"{PREFIX}:global:auth:online:user:{TENANT_ID}:99"
    assert await raw.zscore(victim_index, "someone-else") is None
    assert [online.sid for online in await idle_tokens.list_devices(TENANT_ID, USER_ID)] == ["mine"]


async def test_keeping_a_session_alive_reports_it_is_still_there(
    tokens: TokenRepository, idle_tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    await save(tokens)
    await go_idle(raw, SID, minutes=10)

    assert await idle_tokens.keep_alive(SID, idle_timeout=IDLE_TIMEOUT) is True

    assert await tokens.load(ACCESS_DIGEST) is not None


async def test_keeping_an_idle_session_alive_kills_it_instead(
    tokens: TokenRepository, idle_tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    await save(tokens)
    await go_idle(raw, SID, minutes=20)

    assert await idle_tokens.keep_alive(SID, idle_timeout=IDLE_TIMEOUT) is False

    assert await tokens.load(ACCESS_DIGEST) is None
    assert await tokens.list_devices(TENANT_ID, USER_ID) == []


async def test_a_long_lived_but_active_session_is_not_idle(
    tokens: TokenRepository, idle_tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    """判的是"上次来过之后多久"，不是"登录到现在多久"：登了一整天但一直在用的人不该被踢。"""
    await save_device(tokens, "pc", login_at=datetime.now(UTC) - timedelta(days=1))
    await go_idle(raw, "pc", minutes=1)

    assert await idle_tokens.keep_alive("pc", idle_timeout=IDLE_TIMEOUT) is True

    assert [online.sid for online in await idle_tokens.list_devices(TENANT_ID, USER_ID)] == ["pc"]


async def test_a_session_with_no_activity_record_falls_back_to_its_login_time(
    tokens: TokenRepository, idle_tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    """活跃时间的 key 被人工删过时，判成"从登录起就没动过"，比当成永远活跃安全。"""
    await save_device(tokens, "pc", login_at=datetime.now(UTC) - timedelta(hours=2))
    await raw.delete(f"{PREFIX}:global:auth:seen:pc")

    assert await idle_tokens.list_devices(TENANT_ID, USER_ID) == []


async def test_revoking_the_others_keeps_the_current_one(tokens: TokenRepository) -> None:
    await save_device(tokens, "phone")
    await save_device(tokens, "pad")
    await save_device(tokens, "pc")

    kicked = await tokens.revoke_others(TENANT_ID, USER_ID, keep_sid="pc")

    assert kicked == 2
    assert [o.sid for o in await tokens.list_devices(TENANT_ID, USER_ID)] == ["pc"]
    assert await tokens.load("a-phone") is None


async def test_revoking_the_others_when_there_is_only_one_device(tokens: TokenRepository) -> None:
    await save_device(tokens, "pc")

    assert await tokens.revoke_others(TENANT_ID, USER_ID, keep_sid="pc") == 0


async def test_rotating_a_live_device_swaps_its_tokens(tokens: TokenRepository) -> None:
    await save(tokens)
    new_access, new_refresh = "b" * 64, "s" * 64

    written = await tokens.rotate(
        sid=SID,
        session=a_session(refresh_digest=new_refresh),
        record=a_record(access_digest=new_access),
        device=a_device(access_digest=new_access, refresh_digest=new_refresh),
        ttl=SESSION_TTL,
    )

    assert written is True
    assert await tokens.load(new_access) is not None


async def test_rotating_a_revoked_device_writes_nothing(tokens: TokenRepository) -> None:
    """没有这道判断，"秒踢"会被续签绕过去：被踢的那台拿手里的刷新令牌换一对新的就复活了。"""
    await save(tokens)
    await tokens.revoke(TENANT_ID, USER_ID, SID)
    new_access, new_refresh = "b" * 64, "s" * 64

    written = await tokens.rotate(
        sid=SID,
        session=a_session(refresh_digest=new_refresh),
        record=a_record(access_digest=new_access),
        device=a_device(access_digest=new_access, refresh_digest=new_refresh),
        ttl=SESSION_TTL,
    )

    assert written is False
    assert await tokens.load(new_access) is None
    assert await tokens.list_devices(TENANT_ID, USER_ID) == []


# --- 按端配的时长 -----------------------------------------------------------


async def test_a_client_that_never_expires_writes_keys_without_a_deadline(
    tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    """`sys_client.timeout = -1` 的端签出来的 key 一个期限都不带。

    代价是它们不再自己回收，只能靠登出、踢人和闲置超时清掉——这条写在 `save` 的 docstring 上。
    """
    await tokens.save(sid=SID, session=a_session(), record=a_record(), device=a_device(), ttl=None)

    for key in await raw.keys("*"):
        assert await raw.ttl(key) == -1


async def test_a_short_lived_client_does_not_cut_the_index_short(
    tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    """两份在线索引是一个账号所有设备共用的，所以只延长、不缩短。

    缩短的话，一次一小时的登录会把整份索引的寿命拉到一小时，那些还能活七天的设备就跟着从
    在线列表里消失了——设备 key 还在，人还登着，列表上却看不见也踢不掉。
    """
    await save_device(tokens, "pc")
    index = f"{PREFIX}:global:auth:online:user:{TENANT_ID}:{USER_ID}"
    assert await raw.ttl(index) > timedelta(days=6).total_seconds()

    await tokens.save(
        sid="kiosk",
        session=a_session(sid="kiosk", refresh_digest="r-kiosk"),
        record=a_record(sid="kiosk", access_digest="a-kiosk"),
        device=a_device(access_digest="a-kiosk", refresh_digest="r-kiosk"),
        ttl=timedelta(hours=1),
    )

    assert await raw.ttl(index) > timedelta(days=6).total_seconds()


async def test_a_client_that_never_expires_clears_the_index_deadline(
    tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    """同上的极端一档：不限期限的设备进来之后，索引也不能到点就整份消失。"""
    await save_device(tokens, "pc")
    index = f"{PREFIX}:global:auth:online:user:{TENANT_ID}:{USER_ID}"

    await tokens.save(
        sid="forever",
        session=a_session(sid="forever", refresh_digest="r-forever"),
        record=a_record(sid="forever", access_digest="a-forever"),
        device=a_device(access_digest="a-forever", refresh_digest="r-forever"),
        ttl=None,
    )

    assert await raw.ttl(index) == -1


async def test_each_device_is_judged_idle_by_its_own_client(
    idle_tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    """一份列表里混着不同的端，闲置阈值各按各的算，不是整份用同一个。"""
    strict = a_device(
        access_digest="a-strict", refresh_digest="r-strict", idle_timeout_seconds=5 * 60
    )
    relaxed = a_device(
        access_digest="a-relaxed", refresh_digest="r-relaxed", idle_timeout_seconds=8 * 60 * 60
    )
    for sid, device in (("strict", strict), ("relaxed", relaxed)):
        await idle_tokens.save(
            sid=sid,
            session=a_session(sid=sid, refresh_digest=device.refresh_digest),
            record=a_record(sid=sid, access_digest=device.access_digest),
            device=device,
            ttl=SESSION_TTL,
        )
        await go_idle(raw, sid, minutes=30)

    devices = await idle_tokens.list_devices(TENANT_ID, USER_ID)

    assert [online.sid for online in devices] == ["relaxed"]


async def test_a_device_that_never_goes_idle_outlives_the_global_threshold(
    idle_tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    """`0` 是那个端明确配的"不限"，压过仓储上那个全局兜底值。

    它和 `None` 必须分得开：后者才是"这条记录是加字段之前写的，按全局配置算"。
    """
    await idle_tokens.save(
        sid=SID,
        session=a_session(),
        record=a_record(),
        device=a_device(idle_timeout_seconds=0),
        ttl=SESSION_TTL,
    )
    await go_idle(raw, SID, minutes=600)

    assert [online.sid for online in await idle_tokens.list_devices(TENANT_ID, USER_ID)] == [SID]


async def test_an_older_device_without_a_threshold_falls_back_to_the_global_one(
    tokens: TokenRepository, idle_tokens: TokenRepository, raw: FakeAsyncRedis
) -> None:
    """加这个字段之前签发的设备记录里是 None，那批会话仍然按全局配置判。"""
    await save(tokens)
    assert (await tokens.load_device(SID)) is not None
    await go_idle(raw, SID, minutes=20)

    assert await idle_tokens.list_devices(TENANT_ID, USER_ID) == []
