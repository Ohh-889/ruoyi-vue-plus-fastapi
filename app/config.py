from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "skroc-fast"
    app_env: str = "development"
    app_debug: bool = False
    api_prefix: str = "/api"

    redis_url: str = "redis://localhost:6379/0"
    # 所有 redis key 的统一前缀，留空则不加前缀
    redis_prefix: str = "skroc"
    redis_decode_responses: bool = True

    # 操作日志的 IP 是否信任 X-Forwarded-For。该头客户端可伪造，只有确认前面挂了会覆写它的
    # 可信代理时才打开，否则审计日志里的 IP 不可信。
    oper_log_trust_proxy: bool = False

    # 图形验证码。关掉后 GET /auth/code 只回一个 captcha_enabled=false，不出图也不写 redis，
    # 前端据此不显示验证码输入框。**关掉等于登录接口失去了唯一的机器人防线**，只在内网部署
    # 或本地开发时关。
    captcha_enabled: bool = True
    # char：图上画什么答案就是什么；math：图上是算式（3+5=?），答案是算出来的结果。
    captcha_type: Literal["char", "math"] = "char"
    # 字符验证码的位数。4 位是可用性和强度的常规折中，再长用户会开始抱怨。
    captcha_char_length: int = 4
    # 算术验证码每个操作数的位数：1 → 个位数相加，2 → 两位数。给人心算，不要调大。
    captcha_number_length: int = 1
    # 验证码有效期（分钟）。对齐 RuoYi 的 CAPTCHA_EXPIRATION=2：够填完表单，又短到让
    # 打码平台来不及批量转卖。
    captcha_expire_minutes: int = 2

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
