"""每条接口卡的是哪个权限码。

test_router.py 里的会话拿着通配符，什么都过得去，所以它证明不了"这条接口要求的是
`system:config:add` 而不是别的"。这里反过来验：把**除了它要的那一个**之外的码全给上，还得
被挡回来。挂错码、漏挂、复制粘贴串了行，都只有这个方向验得出来。

不需要 service 替身：拦在依赖里，端点根本不会执行。
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.config.constants import ConfigPerm
from tests.conftest import grant

# 每条接口和它要求的码。和 RuoYi SysConfigController 上的 @SaCheckPermission 逐条对齐。
ENDPOINTS = [
    ("GET", "/list", ConfigPerm.LIST),
    ("POST", "/export", ConfigPerm.EXPORT),
    ("GET", "/1", ConfigPerm.QUERY),
    ("POST", "", ConfigPerm.ADD),
    ("PUT", "", ConfigPerm.EDIT),
    ("PUT", "/updateByKey", ConfigPerm.EDIT),
    ("DELETE", "/refreshCache", ConfigPerm.REMOVE),
    ("DELETE", "/1", ConfigPerm.REMOVE),
]


@pytest.fixture(autouse=True)
def _clean_overrides() -> Iterator[None]:
    yield

    app.dependency_overrides.clear()


@pytest.mark.parametrize(("method", "path", "required"), ENDPOINTS)
def test_an_endpoint_refuses_a_session_missing_exactly_its_own_code(
    client: TestClient, v1_prefix: str, method: str, path: str, required: ConfigPerm
) -> None:
    grant(*(code for code in ConfigPerm if code is not required))

    response = client.request(method, f"{v1_prefix}/system/config{path}")

    assert response.status_code == 403, f"{method} {path} 没有卡住 {required}"
    assert response.json()["msg"] == "没有权限执行该操作"


def test_an_anonymous_caller_is_turned_away(client: TestClient, v1_prefix: str) -> None:
    response = client.get(f"{v1_prefix}/system/config/list")

    assert response.status_code == 401
