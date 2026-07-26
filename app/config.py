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

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
