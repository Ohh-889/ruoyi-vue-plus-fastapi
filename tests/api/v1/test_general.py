from fastapi.testclient import TestClient


def test_root(client: TestClient, v1_prefix: str) -> None:
    response = client.get(f"{v1_prefix}/")

    assert response.status_code == 200
    assert response.json() == {"message": "skroc-fast is running"}
