from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from tests.crypto_keys import KeyPair, app_key_pair


@pytest.fixture(scope="session")
def key_pair() -> KeyPair:
    """应用配的那对密钥，根 conftest 已经把私钥灌进环境变量了。"""
    return app_key_pair()


@pytest.fixture(scope="session")
def client() -> Iterator[TestClient]:
    # 用上下文管理器才会跑 lifespan，redis 客户端是懒连接，不需要真的起一个 redis
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def v1_prefix() -> str:
    return f"{get_settings().api_prefix}/v1"
