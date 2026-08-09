"""每条接口卡的是哪个权限码。

test_router.py 里的会话拿着通配符，什么都过得去，所以它证明不了"这条接口要求的是
`system:post:add` 而不是别的"。这里反过来验：把**除了它要的那一个**之外的码全给上，还得
被挡回来。挂错码、漏挂、复制粘贴串了行，都只有这个方向验得出来。

不需要 service 替身：拦在依赖里，端点根本不会执行。
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.post.constants import PostPerm
from tests.conftest import grant

# 每条接口和它要求的码。和 RuoYi SysPostController 上的 @SaCheckPermission 逐条对齐。
ENDPOINTS = [
    ("GET", "/list", PostPerm.LIST),
    ("GET", "/deptTree", PostPerm.LIST),
    ("GET", "/optionselect", PostPerm.QUERY),
    ("GET", "/1", PostPerm.QUERY),
    ("POST", "", PostPerm.ADD),
    ("PUT", "", PostPerm.EDIT),
    ("DELETE", "/1", PostPerm.REMOVE),
    ("POST", "/export", PostPerm.EXPORT),
]


@pytest.fixture(autouse=True)
def _clean_overrides() -> Iterator[None]:
    yield

    app.dependency_overrides.clear()


@pytest.mark.parametrize(("method", "path", "required"), ENDPOINTS)
def test_an_endpoint_refuses_a_session_missing_exactly_its_own_code(
    client: TestClient, v1_prefix: str, method: str, path: str, required: PostPerm
) -> None:
    grant(*(code for code in PostPerm if code is not required))

    response = client.request(method, f"{v1_prefix}/system/post{path}")

    assert response.status_code == 403, f"{method} {path} 没有卡住 {required}"
    assert response.json()["msg"] == "没有权限执行该操作"


def test_the_refusal_does_not_say_which_code_is_missing(client: TestClient, v1_prefix: str) -> None:
    """文案说了缺哪条，等于给外部提供一个枚举系统内部权限点的接口。"""
    grant("system:role:list")

    body = client.get(f"{v1_prefix}/system/post/list").json()

    assert PostPerm.LIST not in body["msg"]


def test_permission_is_checked_before_the_body_is_validated(
    client: TestClient, v1_prefix: str
) -> None:
    """没权限的人拿到 403，不是 422。

    反过来的话，他能靠故意传错参数把接口的入参结构试出来——校验错误会把字段名和类型
    一起报回去。
    """
    grant("system:post:list")

    response = client.post(f"{v1_prefix}/system/post", json={"postSort": "不是数字"})

    assert response.status_code == 403


def test_the_wildcard_holder_passes_every_gate(client: TestClient, v1_prefix: str) -> None:
    """超管手里只有一条 `*:*:*`，不该为他在校验里写特判。"""
    grant()

    response = client.get(f"{v1_prefix}/system/post/list")

    assert response.status_code != 403
