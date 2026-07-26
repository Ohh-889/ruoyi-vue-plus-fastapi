from functools import lru_cache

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

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
