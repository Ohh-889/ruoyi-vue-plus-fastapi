from fastapi.testclient import TestClient


def test_root(client: TestClient, v1_prefix: str) -> None:
    response = client.get(f"{v1_prefix}/")

    assert response.status_code == 200
    assert response.text == "欢迎使用skroc-fast后台管理框架，请通过前端地址访问。"
    assert response.headers["content-type"].startswith("text/plain")
