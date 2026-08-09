"""导出接口。

响应不是 `R` 信封而是 xlsx 文件流，所以断言直接读回文件内容：表头和字段名一样是和使用方的
契约，改了要在这里失败。
"""

from collections.abc import AsyncIterator, Iterator, Sequence
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from python_calamine import load_workbook

from app.core.excel import XLSX_MEDIA_TYPE
from app.main import app
from app.modules.auth.dependencies import get_super_admin
from app.modules.client.api.deps import get_client_labels, get_client_service
from app.modules.client.api.labels import ClientLabels
from app.modules.client.listing import ClientCriteria
from app.modules.client.service import ClientView
from app.shared.enums import Status

ADMIN_ID = 1
EXPORT_HEADER = [
    "id",
    "客户端id",
    "客户端key",
    "客户端秘钥",
    "授权类型",
    "token活跃超时时间",
    "token固定超时时间",
    "状态",
]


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
        "status": Status.DISABLED,
    }
    fields.update(overrides)
    return ClientView(**fields)  # type: ignore[arg-type]


class Session:
    user_id = ADMIN_ID
    tenant_id = "000000"


class FakeClientService:
    """只提供导出这一条用得上的方法。"""

    def __init__(self, pages: Sequence[list[ClientView]]) -> None:
        self.pages = pages
        self.criteria: list[ClientCriteria] = []

    async def iter_export_pages(self, criteria: ClientCriteria) -> AsyncIterator[list[ClientView]]:
        self.criteria.append(criteria)
        for page in self.pages:
            yield page


def labels() -> ClientLabels:
    return ClientLabels(status={"0": "正常", "1": "停用"})


def override(service: FakeClientService) -> None:
    app.dependency_overrides[get_client_service] = lambda: service
    app.dependency_overrides[get_super_admin] = Session
    app.dependency_overrides[get_client_labels] = labels


@pytest.fixture
def clients() -> Iterator[FakeClientService]:
    service = FakeClientService([[a_view()]])
    override(service)

    yield service

    app.dependency_overrides.clear()


def rows_of(content: bytes) -> list[list]:
    return list(load_workbook(BytesIO(content)).get_sheet_by_index(0).iter_rows())


def test_export_returns_a_spreadsheet_not_an_envelope(
    client: TestClient, v1_prefix: str, clients: FakeClientService
) -> None:
    response = client.post(f"{v1_prefix}/system/client/export")

    assert response.status_code == 200
    assert response.headers["content-type"] == XLSX_MEDIA_TYPE
    assert "filename*=UTF-8''" in response.headers["content-disposition"]


def test_export_headers_are_the_contract(
    client: TestClient, v1_prefix: str, clients: FakeClientService
) -> None:
    response = client.post(f"{v1_prefix}/system/client/export")

    assert rows_of(response.content)[0] == EXPORT_HEADER


def test_export_writes_the_status_label_and_the_joined_grant_types(
    client: TestClient, v1_prefix: str, clients: FakeClientService
) -> None:
    row = rows_of(client.post(f"{v1_prefix}/system/client/export").content)[1]

    assert row == [
        2,
        "e5cd7e4891bf95d1d19206ce24a7b32e",
        "pc",
        "pc123",
        "password,social",
        1800,
        604800,
        "停用",
    ]


def test_export_leaves_out_the_columns_ruoyi_does_not_export(
    client: TestClient, v1_prefix: str, clients: FakeClientService
) -> None:
    """`grantType` 和 `deviceType` 在 RuoYi 那边没标 @ExcelProperty，不该出现在文件里。"""
    header = rows_of(client.post(f"{v1_prefix}/system/client/export").content)[0]

    assert "设备类型" not in header


def test_export_takes_the_same_filters_as_the_list(
    client: TestClient, v1_prefix: str, clients: FakeClientService
) -> None:
    client.post(f"{v1_prefix}/system/client/export", params={"clientKey": "pc", "status": "0"})

    assert clients.criteria[0].client_key == "pc"
    assert clients.criteria[0].status == Status.NORMAL


def test_export_walks_every_page(client: TestClient, v1_prefix: str) -> None:
    override(FakeClientService([[a_view(2)], [a_view(3, client_key="app")]]))

    response = client.post(f"{v1_prefix}/system/client/export")

    assert [row[2] for row in rows_of(response.content)] == ["客户端key", "pc", "app"]
    app.dependency_overrides.clear()


def test_paging_parameters_are_ignored_instead_of_refused(
    client: TestClient, v1_prefix: str
) -> None:
    """列表页和导出复用同一套 query，前端还在带 current/size。

    收下不生效比 422 更重要：照旧带着分页参数的前端不该突然导不出东西。传了也仍然是全量，
    不是只导那一页。
    """
    override(FakeClientService([[a_view(2)], [a_view(3, client_key="app")]]))

    response = client.post(f"{v1_prefix}/system/client/export", params={"current": 2, "size": 1})

    app.dependency_overrides.clear()
    assert response.status_code == 200
    assert [row[2] for row in rows_of(response.content)] == ["客户端key", "pc", "app"]


def test_export_does_not_advertise_paging_parameters(client: TestClient, v1_prefix: str) -> None:
    """Swagger 上不该出现填了不生效的分页参数，排序照旧要有。"""
    spec = client.get("/openapi.json").json()
    parameters = spec["paths"][f"{v1_prefix}/system/client/export"]["post"]["parameters"]

    names = {parameter["name"] for parameter in parameters}
    assert "orderByColumn" in names
    assert names.isdisjoint({"current", "size", "pageNum", "pageSize"})
