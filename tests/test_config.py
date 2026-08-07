"""配置项之间的约束。单个字段的取值范围由 pydantic 自己管，这里只测那些"两个开关必须
配套"的规则 —— 它们配错时不会当场报错，只会安静地不生效。
"""

from __future__ import annotations

import pytest

from app.config import Settings


def test_an_idle_timeout_without_last_seen_is_refused() -> None:
    """闲置超时靠活跃时间判定。放过这种组合的话，部署方以为闲置会话会被清掉，实际一条都
    不会掉线，而且不看在线列表根本发现不了。"""
    with pytest.raises(ValueError, match="AUTH_TRACK_LAST_SEEN"):
        Settings(auth_idle_timeout_minutes=30, auth_track_last_seen=False)


def test_turning_off_last_seen_alone_is_fine() -> None:
    settings = Settings(auth_track_last_seen=False)

    assert settings.auth_idle_timeout_minutes == 0
