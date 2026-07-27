"""接口测试的装配：把仓储和发号器换成内存实现。

**接口测试不需要 redis** —— 这正是 `api/v1/deps.py` 把装配集中在一处换来的好处。
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.order.api.v1.deps import get_order_repository, get_serial_generator
from tests.modules.order.conftest import InMemoryOrderRepository, StubSerialGenerator


@pytest.fixture
def order_client(
    client: TestClient, repo: InMemoryOrderRepository, serials: StubSerialGenerator
) -> Iterator[TestClient]:
    app.dependency_overrides[get_order_repository] = lambda: repo
    app.dependency_overrides[get_serial_generator] = lambda: serials
    yield client
    app.dependency_overrides.clear()
