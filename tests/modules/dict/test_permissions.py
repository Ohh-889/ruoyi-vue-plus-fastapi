"""每条接口卡的是哪个权限码。

test_router.py 里的会话拿着通配符，什么都过得去，所以它证明不了"这条接口要求的是
`system:dict:add` 而不是别的"。这里反过来验：把**除了它要的那一个**之外的码全给上，还得
被挡回来。挂错码、漏挂、复制粘贴串了行，都只有这个方向验得出来。

字典类型和字典数据两组接口共用同一批码，所以放在同一张表里。

不需要 service 替身：拦在依赖里，端点根本不会执行。
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.dict.constants import DictPerm
from tests.conftest import grant

# 每条接口和它要求的码。和 RuoYi SysDictTypeController / SysDictDataController 上的
# @SaCheckPermission 逐条对齐。
ENDPOINTS = [
    ("GET", "/type/list", DictPerm.LIST),
    ("GET", "/type/optionselect", DictPerm.LIST),
    ("POST", "/type/export", DictPerm.EXPORT),
    ("POST", "/type", DictPerm.ADD),
    ("PUT", "/type", DictPerm.EDIT),
    ("DELETE", "/type/refreshCache", DictPerm.REMOVE),
    ("DELETE", "/type/1", DictPerm.REMOVE),
    ("GET", "/type/1", DictPerm.QUERY),
    ("GET", "/data/list", DictPerm.LIST),
    ("POST", "/data/export", DictPerm.EXPORT),
    ("POST", "/data", DictPerm.ADD),
    ("PUT", "/data", DictPerm.EDIT),
    ("DELETE", "/data/1", DictPerm.REMOVE),
    ("GET", "/data/1", DictPerm.QUERY),
]


@pytest.fixture(autouse=True)
def _clean_overrides() -> Iterator[None]:
    yield

    app.dependency_overrides.clear()


@pytest.mark.parametrize(("method", "path", "required"), ENDPOINTS)
def test_an_endpoint_refuses_a_session_missing_exactly_its_own_code(
    client: TestClient, v1_prefix: str, method: str, path: str, required: DictPerm
) -> None:
    grant(*(code for code in DictPerm if code is not required))

    response = client.request(method, f"{v1_prefix}/system/dict{path}")

    assert response.status_code == 403, f"{method} {path} 没有卡住 {required}"
    assert response.json()["msg"] == "没有权限执行该操作"


def test_reading_a_type_only_needs_a_login(client: TestClient, v1_prefix: str) -> None:
    """前端每渲染一个下拉框都要打这条，挂上权限点等于让普通用户的页面全是空选项。"""
    grant("system:post:list")

    response = client.get(f"{v1_prefix}/system/dict/data/type/sys_normal_disable")

    assert response.status_code != 403


def test_an_anonymous_caller_is_turned_away(client: TestClient, v1_prefix: str) -> None:
    response = client.get(f"{v1_prefix}/system/dict/type/list")

    assert response.status_code == 401
