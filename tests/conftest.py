from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.core.fieldcrypt import Keyring
from app.main import app
from tests.crypto_keys import KeyPair, generate_key_pair
from tests.field_keys import make_keyring


@pytest.fixture(scope="session")
def key_pair() -> KeyPair:
    """生成一次复用，2048 位密钥每个用例现生成会明显拖慢测试。"""
    return generate_key_pair()


@pytest.fixture
def keyring() -> Keyring:
    """字段加密密钥环，只有一个 k1。轮换场景在用例里自己拼。"""
    return make_keyring()


@pytest.fixture(scope="session")
def client() -> Iterator[TestClient]:
    # 用上下文管理器才会跑 lifespan，redis 客户端是懒连接，不需要真的起一个 redis
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def v1_prefix() -> str:
    return f"{get_settings().api_prefix}/v1"
