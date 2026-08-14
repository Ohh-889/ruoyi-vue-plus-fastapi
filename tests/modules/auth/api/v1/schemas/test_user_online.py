"""在线会话怎么翻成列表里的一行。

用例返回的是 `OnlineDevice`，"哪台是本机"这件事只有接口层知道（它拿得到调用方的会话），
所以这条规则在这里测，不在 service 那边。
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.modules.auth.api.v1.schemas import UserOnline
from app.modules.auth.session import AuthSession, DeviceSession, OnlineDevice

LOGIN_AT = datetime(2026, 8, 4, 12, 0, tzinfo=UTC)


def a_device(sid: str = "sid-1", **overrides: object) -> OnlineDevice:
    fields: dict[str, object] = {
        "user_id": 42,
        "tenant_id": "000000",
        "username": "alice",
        "dept_name": "研发部",
        "access_digest": "a",
        "refresh_digest": "r",
        "ip": "10.0.0.1",
        "location": "内网IP",
        "browser": "Chrome",
        "os": "Mac OS X",
        "login_at": LOGIN_AT,
    }
    return OnlineDevice(sid=sid, device=DeviceSession(**(fields | overrides)), last_seen=None)


def a_session(sid: str = "sid-1") -> AuthSession:
    return AuthSession(
        user_id=42,
        tenant_id="000000",
        username="alice",
        nickname="爱丽丝",
        sid=sid,
        dept_name="研发部",
        issued_at=LOGIN_AT,
        expires_at=LOGIN_AT,
        refresh_digest="r",
    )


def test_the_callers_own_device_is_flagged() -> None:
    """标错的话，用户点"下线这台"的第一个后果可能是把自己踢了。"""
    row = UserOnline.from_device(a_device(), a_session())

    assert row.is_current is True


def test_another_device_of_the_same_caller_is_not_flagged() -> None:
    row = UserOnline.from_device(a_device("sid-2"), a_session("sid-1"))

    assert row.is_current is False


def test_an_admin_listing_someone_else_gets_no_flag() -> None:
    """管理端查别人的会话，没有"本机"可标。"""
    row = UserOnline.from_device(a_device())

    assert row.is_current is False


def test_the_department_comes_from_the_listed_session() -> None:
    """管理端那张表每一行是不同的人，填查询者自己的部门就是给所有行贴同一个标签。"""
    row = UserOnline.from_device(a_device(dept_name="市场部"), a_session())

    assert row.dept_name == "市场部"


def test_a_session_issued_before_the_field_existed_has_no_department() -> None:
    """老会话反序列化时这一列是空的，不能把空串当部门名发出去。"""
    row = UserOnline.from_device(a_device(dept_name=""))

    assert row.dept_name is None


def test_the_device_details_come_across() -> None:
    row = UserOnline.from_device(a_device())

    assert row.token_id == "sid-1"
    assert row.username == "alice"
    assert row.ip_address == "10.0.0.1"
    assert row.login_location == "内网IP"
    assert row.browser == "Chrome"
    assert row.os == "Mac OS X"


def test_the_times_are_millisecond_timestamps() -> None:
    """前端那张表按毫秒时间戳格式化，给 ISO 串会显示成 Invalid Date。"""
    seen_at = datetime(2026, 8, 4, 12, 30, tzinfo=UTC)
    online = OnlineDevice(sid="sid-1", device=a_device().device, last_seen=seen_at)

    row = UserOnline.from_device(online)

    assert row.login_time == int(LOGIN_AT.timestamp() * 1000)
    assert row.last_seen_time == int(seen_at.timestamp() * 1000)


def test_a_device_without_a_last_seen_reports_none() -> None:
    """关掉 AUTH_TRACK_LAST_SEEN 时这一列没有值，不能拿登录时间冒充。"""
    row = UserOnline.from_device(a_device())

    assert row.last_seen_time is None
