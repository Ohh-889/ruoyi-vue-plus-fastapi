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
from app.modules.auth.dependencies import get_super_admin
from app.modules.operlog.api.deps import get_oper_log_labels, get_oper_log_service
from app.modules.operlog.api.labels import OperLogLabels
from app.modules.operlog.listing import OperLogCriteria
from app.modules.operlog.service import OperLogView

EXPORT_HEADER = [
    "日志主键",
    "操作模块",
    "业务类型",
    "请求方法",
    "请求方式",
    "操作类别",
    "操作人员",
    "部门名称",
    "请求地址",
    "操作地址",
    "操作地点",
    "请求参数",
    "返回参数",
    "状态",
    "错误消息",
    "操作时间",
    "消耗时间",
]


def a_view(oper_id: int = 1, **overrides: object) -> OperLogView:
    fields: dict[str, object] = {
        "id": oper_id,
        "tenant_id": "000000",
        "title": "用户管理",
        "business_type": 3,
        "method": "app.modules.user.api.v1.routes.delete_users",
        "request_method": "DELETE",
        "operator_type": 1,
        "oper_name": "admin",
        "dept_name": "研发部门",
        "oper_url": "/api/v1/system/user/2",
        "oper_ip": "10.0.0.9",
        "oper_location": "内网IP",
        "oper_param": '{"query": {}}',
        "json_result": '{"code": "0000"}',
        "status": 1,
        "error_msg": "UserNotFound: 用户不存在",
        "oper_time": datetime(2026, 8, 5, 10, 30, 0),
        "cost_time": 12,
    }
    fields.update(overrides)
    return OperLogView(**fields)  # type: ignore[arg-type]


class Session:
    user_id = 1
    tenant_id = "000000"


class FakeOperLogService:
    """只提供导出这一条用得上的方法。"""

    def __init__(self, pages: Sequence[list[OperLogView]]) -> None:
        self.pages = pages
        self.criteria: list[OperLogCriteria] = []

    async def iter_export_pages(
        self, criteria: OperLogCriteria
    ) -> AsyncIterator[list[OperLogView]]:
        self.criteria.append(criteria)
        for page in self.pages:
            yield page


def labels() -> OperLogLabels:
    return OperLogLabels(
        business_type={"0": "其他", "1": "新增", "3": "删除", "9": "清空数据"},
        status={"0": "成功", "1": "失败"},
    )


def override(service: FakeOperLogService) -> None:
    app.dependency_overrides[get_oper_log_service] = lambda: service
    app.dependency_overrides[get_super_admin] = Session
    app.dependency_overrides[get_oper_log_labels] = labels


@pytest.fixture
def logs() -> Iterator[FakeOperLogService]:
    service = FakeOperLogService([[a_view()]])
    override(service)

    yield service

    app.dependency_overrides.clear()


def rows_of(content: bytes) -> list[list]:
    return list(load_workbook(BytesIO(content)).get_sheet_by_index(0).iter_rows())


def test_export_returns_a_spreadsheet_not_an_envelope(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    response = client.post(f"{v1_prefix}/monitor/operlog/export")

    assert response.status_code == 200
    assert response.headers["content-type"] == XLSX_MEDIA_TYPE
    assert "filename*=UTF-8''" in response.headers["content-disposition"]


def test_export_headers_are_the_contract(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    response = client.post(f"{v1_prefix}/monitor/operlog/export")

    assert rows_of(response.content)[0] == EXPORT_HEADER


def test_export_writes_labels_not_raw_codes(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    """一列 "1"、"3" 谁都读不懂，导出文件是给人看的。"""
    row = rows_of(client.post(f"{v1_prefix}/monitor/operlog/export").content)[1]

    assert row[:3] == [1, "用户管理", "删除"]
    assert row[5] == "后台用户"
    assert row[13] == "失败"


def test_export_keeps_the_rest_of_the_row_as_stored(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    row = rows_of(client.post(f"{v1_prefix}/monitor/operlog/export").content)[1]

    assert row[3:5] == ["app.modules.user.api.v1.routes.delete_users", "DELETE"]
    assert row[6:13] == [
        "admin",
        "研发部门",
        "/api/v1/system/user/2",
        "10.0.0.9",
        "内网IP",
        '{"query": {}}',
        '{"code": "0000"}',
    ]
    assert row[14:] == ["UserNotFound: 用户不存在", datetime(2026, 8, 5, 10, 30, 0), 12]


def test_a_code_the_dictionary_does_not_know_falls_back_to_the_number(
    client: TestClient, v1_prefix: str
) -> None:
    """还没配字典的部署照样导得出东西，不该是一列空白。"""
    override(FakeOperLogService([[a_view(business_type=8, operator_type=7, status=9)]]))

    row = rows_of(client.post(f"{v1_prefix}/monitor/operlog/export").content)[1]

    app.dependency_overrides.clear()
    assert (row[2], row[5], row[13]) == ("8", "7", "9")


def test_export_leaves_out_the_tenant_column(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    """`tenantId` 在 RuoYi 那边没标 @ExcelProperty，导出文件里也不该有租户号。"""
    header = rows_of(client.post(f"{v1_prefix}/monitor/operlog/export").content)[0]

    assert "租户编号" not in header
    assert "tenantId" not in header


def test_export_takes_the_same_filters_as_the_list(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    client.post(
        f"{v1_prefix}/monitor/operlog/export",
        params={"title": "用户", "operName": "admin", "businessTypes": "1,3", "status": 1},
    )

    criteria = logs.criteria[0]
    assert (criteria.title, criteria.oper_name) == ("用户", "admin")
    assert (criteria.business_types, criteria.status) == ((1, 3), 1)


def test_export_walks_every_page(client: TestClient, v1_prefix: str) -> None:
    override(FakeOperLogService([[a_view(1)], [a_view(2, title="角色管理")]]))

    response = client.post(f"{v1_prefix}/monitor/operlog/export")

    app.dependency_overrides.clear()
    assert [row[1] for row in rows_of(response.content)] == ["操作模块", "用户管理", "角色管理"]


def test_paging_parameters_are_ignored_instead_of_refused(
    client: TestClient, v1_prefix: str
) -> None:
    """列表页和导出复用同一套 query，前端还在带 current/size。

    收下不生效比 422 更重要：照旧带着分页参数的前端不该突然导不出东西。传了也仍然是全量，
    不是只导那一页。
    """
    override(FakeOperLogService([[a_view(1)], [a_view(2, title="角色管理")]]))

    response = client.post(f"{v1_prefix}/monitor/operlog/export", params={"current": 2, "size": 1})

    app.dependency_overrides.clear()
    assert response.status_code == 200
    assert [row[1] for row in rows_of(response.content)] == ["操作模块", "用户管理", "角色管理"]


def test_export_does_not_advertise_paging_parameters(client: TestClient, v1_prefix: str) -> None:
    """Swagger 上不该出现填了不生效的分页参数，排序照旧要有。"""
    spec = client.get("/openapi.json").json()
    parameters = spec["paths"][f"{v1_prefix}/monitor/operlog/export"]["post"]["parameters"]

    names = {parameter["name"] for parameter in parameters}
    assert "orderByColumn" in names
    assert names.isdisjoint({"current", "size", "pageNum", "pageSize"})


def test_a_column_the_query_cannot_sort_on_is_refused(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    response = client.post(
        f"{v1_prefix}/monitor/operlog/export", params={"orderByColumn": "operParam", "isAsc": "asc"}
    )

    assert response.status_code == 422
    assert logs.criteria == []
