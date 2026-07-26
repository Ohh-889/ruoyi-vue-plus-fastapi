from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


@pytest.fixture(scope="session")
def client() -> Iterator[TestClient]:
    # 用上下文管理器才会跑 lifespan，redis 客户端是懒连接，不需要真的起一个 redis
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def v1_prefix() -> str:
    return f"{get_settings().api_prefix}/v1"
