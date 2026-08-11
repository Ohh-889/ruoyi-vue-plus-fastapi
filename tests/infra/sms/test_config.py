"""配置校验：凭据缺失要在构造时就报出来，而不是等第一条验证码。"""

from __future__ import annotations

import pytest

from app.infra.sms import SmsConfig, SmsConfigError

from .conftest import SIGN_NAME

COMPLETE = {
    "provider": "tencent",
    "sign_name": SIGN_NAME,
    "access_key_id": "ak",
    "access_key_secret": "sk",
    "sdk_app_id": "1400000000",
}


def test_the_log_channel_needs_no_credentials() -> None:
    """默认部署不配任何服务商账号，构造一个空配置不该让应用起不来。"""
    SmsConfig()


def test_a_disabled_channel_is_not_validated() -> None:
    """关掉短信的部署可以把凭据全留空。"""
    SmsConfig(provider="tencent", enabled=False)


@pytest.mark.parametrize(
    ("missing", "expected"),
    [
        ("access_key_id", "SMS_ACCESS_KEY_ID"),
        ("access_key_secret", "SMS_ACCESS_KEY_SECRET"),
        ("sign_name", "SMS_SIGN_NAME"),
        ("sdk_app_id", "SMS_SDK_APP_ID"),
    ],
)
def test_a_missing_credential_names_the_env_var(missing: str, expected: str) -> None:
    """报错要说清缺的是哪个环境变量，不然部署的人只能一个个试。"""
    with pytest.raises(SmsConfigError, match=expected):
        SmsConfig(**{**COMPLETE, missing: ""})  # type: ignore[arg-type]


def test_a_complete_tencent_config_passes() -> None:
    SmsConfig(**COMPLETE)  # type: ignore[arg-type]
