"""接口层测试：只验证 HTTP 契约。

状态码、响应形状、领域异常有没有被映射成正确的 HTTP —— 业务规则不在这一层重复测，
那些在领域层已经覆盖过了。金字塔的塔尖应该是最薄的一层。
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

PAYLOAD = {
    "customer_id": "C-1",
    "lines": [{"sku": "SKU-1", "name": "商品", "unit_price": "12.50", "quantity": 2}],
}


def data_of(response: Any) -> dict[str, Any]:
    """取信封里的业务数据。断言写 `data_of(r)["serial"]` 比 `r.json()["data"]["serial"]` 好读。"""
    body = response.json()
    assert body["code"] == "0000", body
    return body["data"]


def create(client: TestClient, prefix: str) -> str:
    response = client.post(f"{prefix}/orders", json=PAYLOAD)
    assert response.status_code == 201
    return data_of(response)["serial"]


def test_creating_an_order_returns_201_with_the_serial(
    order_client: TestClient, v1_prefix: str
) -> None:
    response = order_client.post(f"{v1_prefix}/orders", json=PAYLOAD)

    assert response.status_code == 201
    assert data_of(response)["serial"] == "ORD20250727000001"
    assert data_of(response)["status"] == "pending"


def test_money_is_returned_as_a_string_to_keep_precision(
    order_client: TestClient, v1_prefix: str
) -> None:
    response = order_client.post(f"{v1_prefix}/orders", json=PAYLOAD)

    # 不是 25.0——JSON number 会把 25.00 压成 25.0
    assert data_of(response)["total"] == "25.00"


def test_getting_an_unknown_order_returns_404(order_client: TestClient, v1_prefix: str) -> None:
    response = order_client.get(f"{v1_prefix}/orders/ORD-NOPE")

    assert response.status_code == 404
    assert response.json() == {"code": "404", "msg": "订单不存在", "data": None}


def test_paying_twice_returns_409(order_client: TestClient, v1_prefix: str) -> None:
    serial = create(order_client, v1_prefix)
    order_client.post(f"{v1_prefix}/orders/{serial}/pay")

    response = order_client.post(f"{v1_prefix}/orders/{serial}/pay")

    assert response.status_code == 409
    assert response.json()["msg"] == "订单当前状态不允许该操作"


def test_cancelling_a_paid_order_returns_409(order_client: TestClient, v1_prefix: str) -> None:
    serial = create(order_client, v1_prefix)
    order_client.post(f"{v1_prefix}/orders/{serial}/pay")

    response = order_client.post(f"{v1_prefix}/orders/{serial}/cancel", json={"reason": "不想要了"})

    assert response.status_code == 409


def test_cancelling_a_pending_order_succeeds(order_client: TestClient, v1_prefix: str) -> None:
    serial = create(order_client, v1_prefix)

    response = order_client.post(f"{v1_prefix}/orders/{serial}/cancel", json={"reason": "不想要了"})

    assert response.status_code == 200
    assert data_of(response)["status"] == "cancelled"


def test_an_empty_line_list_is_rejected_by_schema_validation(
    order_client: TestClient, v1_prefix: str
) -> None:
    response = order_client.post(f"{v1_prefix}/orders", json={"customer_id": "C-1", "lines": []})

    # 422 来自 schema 校验，没进到领域层——能在边界上挡住的就别让它往里走
    assert response.status_code == 422
    assert response.json()["code"] == "422"


def test_a_negative_price_is_rejected_by_schema_validation(
    order_client: TestClient, v1_prefix: str
) -> None:
    payload = {
        "customer_id": "C-1",
        "lines": [{"sku": "S", "name": "商品", "unit_price": "-1.00", "quantity": 1}],
    }

    response = order_client.post(f"{v1_prefix}/orders", json=payload)

    assert response.status_code == 422
    assert response.json()["data"][0]["field"] == "body.lines.0.unit_price"
