from fastapi.testclient import TestClient


def test_health_check(client: TestClient, v1_prefix: str) -> None:
    response = client.get(f"{v1_prefix}/health")

    assert response.status_code == 200
    assert response.json() == {"code": "0000", "msg": "ok", "data": {"status": "ok"}}
