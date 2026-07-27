"""接口层测试：只验 HTTP 契约。

生成规则和作废规则在下面几层已经覆盖过了，这里不重复测。
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from app.main import app
from app.modules.captcha.api.v1.deps import captcha_enabled
from tests.modules.captcha.conftest import InMemoryCaptchaStore, StubCaptchaFactory


def data_of(response: Any) -> dict[str, Any]:
    body = response.json()
    assert body["code"] == "0000", body
    return body["data"]


def test_getting_a_captcha_returns_the_image_and_its_id(
    captcha_client: TestClient, v1_prefix: str, factory: StubCaptchaFactory
) -> None:
    response = captcha_client.get(f"{v1_prefix}/auth/code")

    assert response.status_code == 200
    data = data_of(response)
    assert data["captcha_enabled"] is True
    assert data["uuid"]
    assert data["img"] == factory.image


def test_the_answer_is_never_part_of_the_response(
    captcha_client: TestClient, v1_prefix: str, factory: StubCaptchaFactory
) -> None:
    response = captcha_client.get(f"{v1_prefix}/auth/code")

    assert factory.code not in response.text


def test_the_returned_id_is_the_one_the_answer_was_stored_under(
    captcha_client: TestClient, v1_prefix: str, store: InMemoryCaptchaStore
) -> None:
    # 对不上的话前端拿回来的 uuid 永远验不过
    response = captcha_client.get(f"{v1_prefix}/auth/code")

    assert list(store.saved) == [data_of(response)["uuid"]]


def test_a_disabled_captcha_only_reports_the_flag(
    captcha_client: TestClient, v1_prefix: str, store: InMemoryCaptchaStore
) -> None:
    app.dependency_overrides[captcha_enabled] = lambda: False

    response = captcha_client.get(f"{v1_prefix}/auth/code")

    assert response.status_code == 200
    assert data_of(response) == {"captcha_enabled": False, "uuid": None, "img": None}
    assert store.saved == {}
