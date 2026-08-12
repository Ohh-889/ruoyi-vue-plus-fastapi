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


def test_a_throttle_window_that_swallows_the_idle_timeout_is_refused() -> None:
    """窗口内的请求不判闲置。窗口够到阈值时，每隔不到一个窗口来一次的会话一次都判不到，
    闲置超时静默失效，而在线列表看上去一切正常。"""
    with pytest.raises(ValueError, match="AUTH_LAST_SEEN_THROTTLE_SECONDS"):
        Settings(auth_idle_timeout_minutes=1, auth_last_seen_throttle_seconds=60)


def test_a_throttle_window_well_under_the_idle_timeout_is_fine() -> None:
    settings = Settings(auth_idle_timeout_minutes=30, auth_last_seen_throttle_seconds=10)

    assert settings.auth_last_seen_throttle_seconds == 10


def test_the_throttle_window_is_unconstrained_when_nothing_judges_idleness() -> None:
    """不判闲置时窗口只影响在线列表那一列的精度，配多大都是部署方自己的取舍。"""
    settings = Settings(auth_idle_timeout_minutes=0, auth_last_seen_throttle_seconds=3600)

    assert settings.auth_last_seen_throttle_seconds == 3600


def test_a_size_is_read_with_its_unit() -> None:
    """大小类配置带单位写，使用点直接当字节数用。"""
    settings = Settings(max_request_body_size="64MiB")

    assert settings.max_request_body_size == 64 * 1024 * 1024


def test_mb_and_mib_are_not_the_same_thing() -> None:
    """pydantic 按 SI 解析，MB 是 10^6；Spring 的 DataSize 把 MB 当 2^20。

    从 RuoYi 的 `max-file-size: 10MB` 照抄数字过来会小 4.86%，钉在这里免得哪天有人
    "顺手统一成 MB"。
    """
    assert Settings(mail_attachment_max_size="10MB").mail_attachment_max_size == 10_000_000
    assert Settings(mail_attachment_max_size="10MiB").mail_attachment_max_size == 10_485_760


def test_a_body_limit_below_an_upload_limit_is_refused() -> None:
    """罩不住的话症状很难查：OSS 配的 50MiB 看着好好的，传 20MiB 却回 413，而错误来自一个
    跟 OSS 毫无关系的中间件。"""
    with pytest.raises(ValueError, match="OSS_MAX_UPLOAD_SIZE"):
        Settings(max_request_body_size="10MiB", oss_max_upload_size="50MiB")


def test_the_body_limit_also_covers_excel_imports() -> None:
    with pytest.raises(ValueError, match="EXCEL_IMPORT_MAX_SIZE"):
        Settings(max_request_body_size="1MiB", oss_max_upload_size="1MiB")


def test_the_body_limit_does_not_cover_direct_uploads() -> None:
    """直传的字节根本不进这个进程，请求体只有一个 token。

    把它一起塞进那条校验的话，想传 2GB 的部署就得把 MAX_REQUEST_BODY_SIZE 也开到 2GB ——
    等于为了一条不经过后端的上传，把所有接口的请求体上限都撤了。
    """
    settings = Settings(
        max_request_body_size="8MiB",
        oss_max_upload_size="8MiB",
        excel_import_max_size="8MiB",
        oss_direct_upload_max_size="2GiB",
    )

    assert settings.oss_direct_upload_max_size > settings.max_request_body_size


def test_a_body_limit_equal_to_an_upload_limit_is_fine() -> None:
    """要求的是"不小于"，正好相等不该被拦。"""
    settings = Settings(
        max_request_body_size="8MiB", oss_max_upload_size="8MiB", excel_import_max_size="8MiB"
    )

    assert settings.max_request_body_size == settings.oss_max_upload_size
