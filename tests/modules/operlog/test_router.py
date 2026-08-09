"""操作日志接口：入参怎么解析、响应长什么样。用例本身在 test_service.py 里。"""

from collections.abc import Iterator, Sequence
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.core.pagination import PageResult, PageWindow, SortDirection, SortItem
from app.main import app
from app.modules.auth.dependencies import get_super_admin
from app.modules.operlog.api.deps import get_oper_log_service
from app.modules.operlog.exceptions import OperLogNotFound
from app.modules.operlog.listing import OperLogCriteria
from app.modules.operlog.service import OperLogView


def a_view(oper_id: int = 1, **overrides: object) -> OperLogView:
    fields: dict[str, object] = {
        "id": oper_id,
        "tenant_id": "000000",
        "title": "用户管理",
        "business_type": 1,
        "method": "app.modules.user.api.v1.routes.create_user",
        "request_method": "POST",
        "operator_type": 1,
        "oper_name": "admin",
        "dept_name": "研发部",
        "oper_url": "/api/v1/system/user",
        "oper_ip": "10.0.0.9",
        "oper_location": "内网IP",
        "oper_param": '{"body": {"userName": "bob"}}',
        "json_result": '{"code": "0000"}',
        "status": 0,
        "error_msg": "",
        "oper_time": datetime(2026, 8, 5, 10, 30, 0),
        "cost_time": 12,
    }
    fields.update(overrides)
    return OperLogView(**fields)  # type: ignore[arg-type]


class FakeOperLogService:
    def __init__(self) -> None:
        self.criteria: list[OperLogCriteria] = []
        self.pages: list[PageWindow] = []
        self.deleted: list[Sequence[int]] = []
        self.cleaned = 0

    async def list_oper_logs(
        self, criteria: OperLogCriteria, page: PageWindow
    ) -> PageResult[OperLogView]:
        self.criteria.append(criteria)
        self.pages.append(page)
        return PageResult(records=[a_view()], total=1)

    async def delete(self, oper_ids: Sequence[int]) -> None:
        if 404 in oper_ids:
            raise OperLogNotFound(404)
        self.deleted.append(oper_ids)

    async def clean(self) -> None:
        self.cleaned += 1


@pytest.fixture
def logs() -> Iterator[FakeOperLogService]:
    service = FakeOperLogService()
    app.dependency_overrides[get_oper_log_service] = lambda: service
    app.dependency_overrides[get_super_admin] = lambda: object()

    yield service

    app.dependency_overrides.pop(get_oper_log_service, None)
    app.dependency_overrides.pop(get_super_admin, None)


def test_the_list_returns_ruoyi_field_names(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    response = client.get(f"{v1_prefix}/monitor/operlog/list")

    assert response.status_code == 200
    assert response.json()["data"] == {
        "records": [
            {
                "operId": 1,
                "tenantId": "000000",
                "title": "用户管理",
                "businessType": 1,
                "method": "app.modules.user.api.v1.routes.create_user",
                "requestMethod": "POST",
                "operatorType": 1,
                "operName": "admin",
                "deptName": "研发部",
                "operUrl": "/api/v1/system/user",
                "operIp": "10.0.0.9",
                "operLocation": "内网IP",
                "operParam": '{"body": {"userName": "bob"}}',
                "jsonResult": '{"code": "0000"}',
                "status": 0,
                "errorMsg": "",
                "operTime": "2026-08-05 10:30:00",
                "costTime": 12,
            }
        ],
        "total": 1,
        "current": 1,
        "size": 10,
    }


def test_the_list_passes_every_filter_through(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    response = client.get(
        f"{v1_prefix}/monitor/operlog/list",
        params={
            "title": "用户",
            "operName": "admin",
            "operIp": "10.0.0",
            "businessType": 1,
            "status": 0,
            "params[beginTime]": "2026-08-01 00:00:00",
            "params[endTime]": "2026-08-31 23:59:59",
        },
    )

    assert response.status_code == 200, response.text
    assert logs.criteria == [
        OperLogCriteria(
            title="用户",
            oper_name="admin",
            oper_ip="10.0.0",
            business_type=1,
            status=0,
            oper_from=datetime(2026, 8, 1, 0, 0, 0),
            oper_to=datetime(2026, 8, 31, 23, 59, 59),
        )
    ]


def test_the_business_types_come_repeated_or_comma_separated(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    """Spring 的 `Integer[]` 两种写法都收，迁过来的前端两种都出现过。"""
    repeated = client.get(f"{v1_prefix}/monitor/operlog/list", params={"businessTypes": ["1", "3"]})
    joined = client.get(f"{v1_prefix}/monitor/operlog/list", params={"businessTypes": "1,3"})

    assert (repeated.status_code, joined.status_code) == (200, 200)
    assert [item.business_types for item in logs.criteria] == [(1, 3), (1, 3)]


def test_a_business_type_that_is_not_a_number_is_refused(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    response = client.get(f"{v1_prefix}/monitor/operlog/list", params={"businessTypes": "1,abc"})

    assert response.status_code == 422
    assert logs.criteria == []


def test_a_business_type_the_project_never_writes_is_still_a_valid_filter(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    """8（生成代码）在前端字典里，本项目不产它。正确答案是查不到，不是 422。"""
    response = client.get(f"{v1_prefix}/monitor/operlog/list", params={"businessType": 8})

    assert response.status_code == 200
    assert logs.criteria[0].business_type == 8


def test_the_list_takes_the_ruoyi_paging_and_sorting_parameters(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    response = client.get(
        f"{v1_prefix}/monitor/operlog/list",
        params={"pageNum": 2, "pageSize": 5, "orderByColumn": "operTime", "isAsc": "descending"},
    )

    assert response.status_code == 200
    assert logs.pages == [PageWindow(current=2, size=5)]
    assert logs.criteria[0].sort == (SortItem(field="operTime", direction=SortDirection.DESC),)
    assert response.json()["data"]["current"] == 2


def test_a_column_the_query_cannot_sort_on_is_refused(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    response = client.get(
        f"{v1_prefix}/monitor/operlog/list",
        params={"orderByColumn": "operParam", "isAsc": "asc"},
    )

    assert response.status_code == 422
    assert logs.criteria == []


def test_a_backwards_time_range_is_refused(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    response = client.get(
        f"{v1_prefix}/monitor/operlog/list",
        params={
            "params[beginTime]": "2026-08-31 00:00:00",
            "params[endTime]": "2026-08-01 00:00:00",
        },
    )

    assert response.status_code == 422
    assert logs.criteria == []


def test_the_ids_to_delete_come_comma_separated(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    response = client.delete(f"{v1_prefix}/monitor/operlog/1,2,3")

    assert response.status_code == 200
    assert logs.deleted == [[1, 2, 3]]


def test_an_id_that_is_not_a_number_never_reaches_the_use_case(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    response = client.delete(f"{v1_prefix}/monitor/operlog/1,abc")

    assert response.status_code == 422
    assert logs.deleted == []


def test_an_unknown_log_answers_404_with_a_fixed_sentence(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    response = client.delete(f"{v1_prefix}/monitor/operlog/404")

    assert response.status_code == 404
    assert response.json()["msg"] == "操作日志不存在"


def test_the_clean_path_is_not_taken_for_a_log_id(
    client: TestClient, v1_prefix: str, logs: FakeOperLogService
) -> None:
    response = client.delete(f"{v1_prefix}/monitor/operlog/clean")

    assert response.status_code == 200
    assert (logs.cleaned, logs.deleted) == (1, [])
