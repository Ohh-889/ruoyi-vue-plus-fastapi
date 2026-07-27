"""接口测试的装配：把生成器和存储换成内存替身。

**接口测试不需要 redis、也不画图** —— `api/v1/deps.py` 把装配集中在一处换来的好处。
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.captcha.api.v1.deps import (
    captcha_enabled,
    get_captcha_factory,
    get_captcha_store,
)
from tests.modules.captcha.conftest import InMemoryCaptchaStore, StubCaptchaFactory


@pytest.fixture
def captcha_client(
    client: TestClient, factory: StubCaptchaFactory, store: InMemoryCaptchaStore
) -> Iterator[TestClient]:
    app.dependency_overrides[get_captcha_factory] = lambda: factory
    app.dependency_overrides[get_captcha_store] = lambda: store
    # 默认按"开着"测；要测关闭分支的用例自己再覆盖一次这个依赖
    app.dependency_overrides[captcha_enabled] = lambda: True
    yield client
    app.dependency_overrides.clear()
