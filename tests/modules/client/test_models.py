"""`Client` 上那条规则的纯单测，不连库。"""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.modules.client.exceptions import ClientDisabled, GrantTypeNotAllowed
from app.shared.enums import Status

from .conftest import make_client


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        ("password", ["password"]),
        ("password,sms,social", ["password", "sms", "social"]),
        # 手改过库的行会带上空格
        (" password , sms ", ["password", "sms"]),
        ("", []),
        (None, []),
        # 末尾多一个逗号不该切出一个空串，空串会命中"这个端什么都开通了"
        ("password,", ["password"]),
    ],
)
def test_the_grant_type_column_is_a_comma_separated_list(
    stored: str | None, expected: list[str]
) -> None:
    assert make_client(grant_type=stored).grant_types == expected


def test_an_enabled_grant_type_passes() -> None:
    make_client(grant_type="password,social").ensure_grant_allowed("password")


def test_a_grant_type_the_client_did_not_open_is_refused() -> None:
    with pytest.raises(GrantTypeNotAllowed):
        make_client(grant_type="password,social").ensure_grant_allowed("sms")


def test_a_prefix_of_an_enabled_grant_type_is_not_enough() -> None:
    """RuoYi 用子串匹配，`sms` 会命中 `sms_code`，这里必须整段相等。"""
    with pytest.raises(GrantTypeNotAllowed):
        make_client(grant_type="sms_code").ensure_grant_allowed("sms")


def test_an_empty_grant_type_matches_nothing() -> None:
    """子串匹配下空串命中一切，等于谁都能绕过这道检查。"""
    with pytest.raises(GrantTypeNotAllowed):
        make_client(grant_type="password").ensure_grant_allowed("")


def test_a_client_with_no_grant_type_at_all_is_refused() -> None:
    with pytest.raises(GrantTypeNotAllowed):
        make_client(grant_type=None).ensure_grant_allowed("password")


def test_a_disabled_client_is_refused() -> None:
    with pytest.raises(ClientDisabled):
        make_client(status=Status.DISABLED).ensure_grant_allowed("password")


def test_a_wrong_grant_type_wins_over_being_disabled() -> None:
    """两条都不满足时报没开通，和 RuoYi 的顺序一致。"""
    with pytest.raises(GrantTypeNotAllowed):
        make_client(status=Status.DISABLED).ensure_grant_allowed("sms")


# --- 会话时长 ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        # 和全局的 AUTH_ACCESS_TOKEN_EXPIRE_MINUTES 默认值是同一个数
        (1800, timedelta(minutes=30)),
        (60, timedelta(minutes=1)),
        # -1 是这两列约定的"永不过期"
        (-1, None),
        # 0 一起归到不限：照字面算成"签发即过期"的话，这个端登进来的人第一个请求就是 401
        (0, None),
    ],
)
def test_the_active_timeout_column_becomes_the_access_token_lifetime(
    stored: int, expected: timedelta | None
) -> None:
    assert make_client(active_timeout=stored).access_ttl == expected


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        (7 * 24 * 60 * 60, timedelta(days=7)),
        (3600, timedelta(hours=1)),
        (-1, None),
        (0, None),
    ],
)
def test_the_timeout_column_becomes_a_session_lifetime(
    stored: int, expected: timedelta | None
) -> None:
    assert make_client(timeout=stored).session_ttl == expected
