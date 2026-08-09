"""客户端管理接口：入参怎么解析、响应长什么样。用例本身在 test_service.py 里。

字段名和路径是和前端的契约，这个文件盯的就是它们别被改掉。
"""

from collections.abc import Iterator, Sequence

import pytest
from fastapi.testclient import TestClient

from app.core.pagination import PageResult, PageWindow
from app.main import app
from app.modules.auth.dependencies import get_super_admin
from app.modules.client.api.deps import get_client_admin_service, get_client_service
from app.modules.client.exceptions import ClientRecordNotFound
from app.modules.client.listing import ClientCriteria
from app.modules.client.service import ClientDraft, ClientView
from app.shared.enums import Status

ADMIN_ID = 1


def a_view(record_id: int = 2, **overrides: object) -> ClientView:
    fields: dict[str, object] = {
        "id": record_id,
        "client_id": "e5cd7e4891bf95d1d19206ce24a7b32e",
        "client_key": "pc",
        "client_secret": "pc123",
        "grant_types": ["password", "social"],
        "device_type": "pc",
        "active_timeout": 1800,
        "timeout": 604800,
        "status": Status.NORMAL,
    }
    fields.update(overrides)
    return ClientView(**fields)  # type: ignore[arg-type]


class Session:
    user_id = ADMIN_ID
    tenant_id = "000000"


class FakeClientService:
    def __init__(self) -> None:
        self.criteria: list[ClientCriteria] = []
        self.pages: list[PageWindow] = []

    async def list_clients(
        self, criteria: ClientCriteria, page: PageWindow
    ) -> PageResult[ClientView]:
        self.criteria.append(criteria)
        self.pages.append(page)
        return PageResult(records=[a_view()], total=1)

    async def get(self, record_id: int) -> ClientView:
        if record_id != 2:
            raise ClientRecordNotFound(record_id)
        return a_view(record_id)


class FakeClientAdminService:
    def __init__(self) -> None:
        self.created: list[ClientDraft] = []
        self.updated: list[tuple[int, ClientDraft]] = []
        self.statuses: list[tuple[str, Status]] = []
        self.deleted: list[Sequence[int]] = []

    async def create(self, draft: ClientDraft) -> ClientView:
        self.created.append(draft)
        return a_view()

    async def update(self, record_id: int, draft: ClientDraft) -> ClientView:
        self.updated.append((record_id, draft))
        return a_view(record_id)

    async def change_status(self, client_id: str, status: Status) -> ClientView:
        self.statuses.append((client_id, status))
        return a_view(status=status)

    async def delete(self, record_ids: Sequence[int]) -> None:
        self.deleted.append(record_ids)


@pytest.fixture
def clients() -> Iterator[FakeClientService]:
    service = FakeClientService()
    app.dependency_overrides[get_client_service] = lambda: service
    app.dependency_overrides[get_super_admin] = Session

    yield service

    app.dependency_overrides.clear()


@pytest.fixture
def admin() -> Iterator[FakeClientAdminService]:
    service = FakeClientAdminService()
    app.dependency_overrides[get_client_admin_service] = lambda: service
    app.dependency_overrides[get_super_admin] = Session

    yield service

    app.dependency_overrides.clear()


def a_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "clientKey": "pc",
        "clientSecret": "pc123",
        "grantTypeList": ["password", "social"],
        "deviceType": "pc",
        "activeTimeout": 1800,
        "timeout": 604800,
    }
    body.update(overrides)
    return body


def test_the_list_returns_the_ruoyi_field_names(
    client: TestClient, v1_prefix: str, clients: FakeClientService
) -> None:
    response = client.get(f"{v1_prefix}/system/client/list")

    assert response.status_code == 200, response.text
    record = response.json()["data"]["records"][0]
    assert record == {
        "id": 2,
        "clientId": "e5cd7e4891bf95d1d19206ce24a7b32e",
        "clientKey": "pc",
        "clientSecret": "pc123",
        "grantType": "password,social",
        "grantTypeList": ["password", "social"],
        "deviceType": "pc",
        "activeTimeout": 1800,
        "timeout": 604800,
        "status": "0",
    }


def test_the_list_passes_the_filters_through(
    client: TestClient, v1_prefix: str, clients: FakeClientService
) -> None:
    client.get(
        f"{v1_prefix}/system/client/list",
        params={"clientKey": "pc", "status": "0", "pageNum": 2, "pageSize": 5},
    )

    assert clients.criteria[0] == ClientCriteria(client_key="pc", status=Status.NORMAL)
    assert clients.pages[0] == PageWindow(2, 5)


def test_a_column_the_query_cannot_sort_on_is_refused(
    client: TestClient, v1_prefix: str, clients: FakeClientService
) -> None:
    response = client.get(
        f"{v1_prefix}/system/client/list",
        params={"orderByColumn": "clientSecret", "isAsc": "asc"},
    )

    assert response.status_code == 422
    assert clients.criteria == []


def test_the_detail_path_does_not_swallow_the_list_path(
    client: TestClient, v1_prefix: str, clients: FakeClientService
) -> None:
    """`/list` 声明在 `/{record_id}` 前面，反过来的话它会被当成主键，然后 422。"""
    listed = client.get(f"{v1_prefix}/system/client/list")
    detail = client.get(f"{v1_prefix}/system/client/2")

    assert listed.status_code == 200
    assert detail.json()["data"]["id"] == 2


def test_a_detail_that_is_not_there_is_a_404(
    client: TestClient, v1_prefix: str, clients: FakeClientService
) -> None:
    response = client.get(f"{v1_prefix}/system/client/9")

    assert response.status_code == 404
    assert response.json()["msg"] == "客户端不存在"


def test_creating_returns_201_and_the_stored_row(
    client: TestClient, v1_prefix: str, admin: FakeClientAdminService
) -> None:
    response = client.post(f"{v1_prefix}/system/client", json=a_body())

    assert response.status_code == 201, response.text
    assert response.json()["msg"] == "新增成功"
    assert admin.created[0] == ClientDraft(
        client_key="pc",
        client_secret="pc123",
        grant_types=("password", "social"),
        device_type="pc",
        active_timeout=1800,
        timeout=604800,
        status=Status.NORMAL,
    )


def test_the_client_id_cannot_be_dictated_by_the_caller(
    client: TestClient, v1_prefix: str, admin: FakeClientAdminService
) -> None:
    """服务端自己算 client_id，请求里带上这个字段也不该有任何效果。"""
    client.post(f"{v1_prefix}/system/client", json=a_body(clientId="whatever"))

    assert admin.created[0].client_key == "pc"


def test_a_grant_type_list_that_is_empty_is_refused(
    client: TestClient, v1_prefix: str, admin: FakeClientAdminService
) -> None:
    response = client.post(f"{v1_prefix}/system/client", json=a_body(grantTypeList=[]))

    assert response.status_code == 422
    assert admin.created == []


def test_a_grant_type_carrying_the_separator_is_refused(
    client: TestClient, v1_prefix: str, admin: FakeClientAdminService
) -> None:
    """混进分隔符的话存下来那一行会被切成谁也匹配不上的碎片。"""
    response = client.post(
        f"{v1_prefix}/system/client", json=a_body(grantTypeList=["password,sms"])
    )

    assert response.status_code == 422
    assert admin.created == []


def test_a_repeated_grant_type_is_stored_once(
    client: TestClient, v1_prefix: str, admin: FakeClientAdminService
) -> None:
    client.post(
        f"{v1_prefix}/system/client", json=a_body(grantTypeList=["password", "password", "sms"])
    )

    assert admin.created[0].grant_types == ("password", "sms")


def test_updating_takes_the_id_from_the_body(
    client: TestClient, v1_prefix: str, admin: FakeClientAdminService
) -> None:
    response = client.put(f"{v1_prefix}/system/client", json=a_body(id=7))

    assert response.status_code == 200, response.text
    assert admin.updated[0][0] == 7


def test_updating_without_an_id_is_refused(
    client: TestClient, v1_prefix: str, admin: FakeClientAdminService
) -> None:
    response = client.put(f"{v1_prefix}/system/client", json=a_body())

    assert response.status_code == 422
    assert admin.updated == []


def test_changing_the_status_locates_the_row_by_client_id(
    client: TestClient, v1_prefix: str, admin: FakeClientAdminService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/client/changeStatus",
        json={"clientId": "e5cd7e4891bf95d1d19206ce24a7b32e", "status": "1"},
    )

    assert response.status_code == 200, response.text
    assert admin.statuses == [("e5cd7e4891bf95d1d19206ce24a7b32e", Status.DISABLED)]
    assert response.json()["data"]["status"] == "1"


def test_a_status_outside_the_enum_is_refused(
    client: TestClient, v1_prefix: str, admin: FakeClientAdminService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/client/changeStatus", json={"clientId": "pc", "status": "9"}
    )

    assert response.status_code == 422
    assert admin.statuses == []


def test_deleting_takes_a_comma_separated_path(
    client: TestClient, v1_prefix: str, admin: FakeClientAdminService
) -> None:
    response = client.delete(f"{v1_prefix}/system/client/1,2,3")

    assert response.status_code == 200, response.text
    assert admin.deleted == [[1, 2, 3]]


def test_a_malformed_id_list_never_reaches_the_use_case(
    client: TestClient, v1_prefix: str, admin: FakeClientAdminService
) -> None:
    response = client.delete(f"{v1_prefix}/system/client/1,abc")

    assert response.status_code == 422
    assert admin.deleted == []
