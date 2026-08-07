"""导出接口。

响应不是 `R` 信封而是 xlsx 文件流，所以断言直接读回文件内容：表头和字段名一样是和使用方的
契约，改了要在这里失败。
"""

from collections.abc import AsyncIterator, Iterator, Sequence
from datetime import datetime
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from python_calamine import load_workbook

from app.core.excel import XLSX_MEDIA_TYPE
from app.main import app
from app.modules.auth.api.deps import get_super_admin
from app.modules.logininfor.api.labels import LoginInfoLabels
from app.modules.logininfor.constants import LoginStatus
from app.modules.logininfor.dependencies import get_login_info_labels, get_login_info_service
from app.modules.logininfor.listing import LoginInfoCriteria
from app.modules.logininfor.service import LoginInfoView

EXPORT_HEADER = [
    "序号",
    "用户账号",
    "客户端",
    "设备类型",
    "登录状态",
    "登录地址",
    "登录地点",
    "浏览器",
    "操作系统",
    "提示消息",
    "访问时间",
]


def a_view(info_id: int = 1, **overrides: object) -> LoginInfoView:
    fields: dict[str, object] = {
        "id": info_id,
        "user_name": "admin",
        "client_key": "pc",
        "device_type": "pc",
        "status": LoginStatus.FAIL,
        "ipaddr": "10.0.0.9",
        "login_location": "内网IP",
        "browser": "Chrome",
        "os": "macOS",
        "msg": "密码错误",
        "login_time": datetime(2026, 8, 5, 10, 30, 0),
    }
    fields.update(overrides)
    return LoginInfoView(**fields)  # type: ignore[arg-type]


class Session:
    user_id = 1
    tenant_id = "000000"


class FakeLoginInfoService:
    """只提供导出这一条用得上的方法。"""

    def __init__(self, pages: Sequence[list[LoginInfoView]]) -> None:
        self.pages = pages
        self.criteria: list[LoginInfoCriteria] = []

    async def iter_export_pages(
        self, criteria: LoginInfoCriteria
    ) -> AsyncIterator[list[LoginInfoView]]:
        self.criteria.append(criteria)
        for page in self.pages:
            yield page


def labels() -> LoginInfoLabels:
    return LoginInfoLabels(
        status={"0": "成功", "1": "失败"},
        device_type={"pc": "PC", "android": "安卓"},
    )


def override(service: FakeLoginInfoService) -> None:
    app.dependency_overrides[get_login_info_service] = lambda: service
    app.dependency_overrides[get_super_admin] = Session
    app.dependency_overrides[get_login_info_labels] = labels


@pytest.fixture
def logs() -> Iterator[FakeLoginInfoService]:
    service = FakeLoginInfoService([[a_view()]])
    override(service)

    yield service

    app.dependency_overrides.clear()


def rows_of(content: bytes) -> list[list]:
    return list(load_workbook(BytesIO(content)).get_sheet_by_index(0).iter_rows())


def test_export_returns_a_spreadsheet_not_an_envelope(
    client: TestClient, v1_prefix: str, logs: FakeLoginInfoService
) -> None:
    response = client.post(f"{v1_prefix}/monitor/logininfor/export")

    assert response.status_code == 200
    assert response.headers["content-type"] == XLSX_MEDIA_TYPE
    assert "filename*=UTF-8''" in response.headers["content-disposition"]


def test_export_headers_are_the_contract(
    client: TestClient, v1_prefix: str, logs: FakeLoginInfoService
) -> None:
    response = client.post(f"{v1_prefix}/monitor/logininfor/export")

    assert rows_of(response.content)[0] == EXPORT_HEADER


def test_export_writes_labels_not_raw_codes(
    client: TestClient, v1_prefix: str, logs: FakeLoginInfoService
) -> None:
    """一列 "0"、"1" 谁都读不懂，导出文件是给人看的。"""
    row = rows_of(client.post(f"{v1_prefix}/monitor/logininfor/export").content)[1]

    assert row[:3] == [1, "admin", "pc"]
    assert row[3:5] == ["PC", "失败"]
    assert row[5:10] == ["10.0.0.9", "内网IP", "Chrome", "macOS", "密码错误"]
    assert row[10] == datetime(2026, 8, 5, 10, 30, 0)


def test_a_value_the_dictionary_does_not_know_falls_back_to_itself(
    client: TestClient, v1_prefix: str
) -> None:
    """还没配字典的部署照样导得出东西，不该是一列空白。"""
    override(FakeLoginInfoService([[a_view(device_type="wearable", status="9")]]))

    row = rows_of(client.post(f"{v1_prefix}/monitor/logininfor/export").content)[1]

    app.dependency_overrides.clear()
    assert row[3:5] == ["wearable", "9"]


def test_export_leaves_out_the_tenant_column(
    client: TestClient, v1_prefix: str, logs: FakeLoginInfoService
) -> None:
    """`tenantId` 在 RuoYi 那边没标 @ExcelProperty，导出文件里也不该有租户号。"""
    header = rows_of(client.post(f"{v1_prefix}/monitor/logininfor/export").content)[0]

    assert "租户编号" not in header
    assert "tenantId" not in header


def test_export_takes_the_same_filters_as_the_list(
    client: TestClient, v1_prefix: str, logs: FakeLoginInfoService
) -> None:
    client.post(
        f"{v1_prefix}/monitor/logininfor/export",
        params={"userName": "admin", "ipaddr": "10.0.0", "status": "1"},
    )

    assert logs.criteria[0].user_name == "admin"
    assert logs.criteria[0].ipaddr == "10.0.0"
    assert logs.criteria[0].status == LoginStatus.FAIL


def test_export_walks_every_page(client: TestClient, v1_prefix: str) -> None:
    override(FakeLoginInfoService([[a_view(1)], [a_view(2, user_name="alice")]]))

    response = client.post(f"{v1_prefix}/monitor/logininfor/export")

    app.dependency_overrides.clear()
    assert [row[1] for row in rows_of(response.content)] == ["用户账号", "admin", "alice"]


def test_paging_parameters_are_ignored_instead_of_refused(
    client: TestClient, v1_prefix: str
) -> None:
    """列表页和导出复用同一套 query，前端还在带 current/size。

    收下不生效比 422 更重要：照旧带着分页参数的前端不该突然导不出东西。传了也仍然是全量，
    不是只导那一页。
    """
    override(FakeLoginInfoService([[a_view(1)], [a_view(2, user_name="alice")]]))

    response = client.post(
        f"{v1_prefix}/monitor/logininfor/export", params={"current": 2, "size": 1}
    )

    app.dependency_overrides.clear()
    assert response.status_code == 200
    assert [row[1] for row in rows_of(response.content)] == ["用户账号", "admin", "alice"]


def test_export_does_not_advertise_paging_parameters(client: TestClient, v1_prefix: str) -> None:
    """Swagger 上不该出现填了不生效的分页参数，排序照旧要有。"""
    spec = client.get("/openapi.json").json()
    parameters = spec["paths"][f"{v1_prefix}/monitor/logininfor/export"]["post"]["parameters"]

    names = {parameter["name"] for parameter in parameters}
    assert "orderByColumn" in names
    assert names.isdisjoint({"current", "size", "pageNum", "pageSize"})


def test_a_column_the_query_cannot_sort_on_is_refused(
    client: TestClient, v1_prefix: str, logs: FakeLoginInfoService
) -> None:
    response = client.post(
        f"{v1_prefix}/monitor/logininfor/export", params={"orderByColumn": "msg", "isAsc": "asc"}
    )

    assert response.status_code == 422
    assert logs.criteria == []
