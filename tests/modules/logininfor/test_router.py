"""登录日志接口：入参怎么解析、响应长什么样。用例本身在 test_service.py 里。"""

from collections.abc import Iterator, Sequence
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.core.pagination import PageResult, PageWindow, SortDirection, SortItem
from app.main import app
from app.modules.auth.api.deps import get_super_admin
from app.modules.logininfor.constants import LoginStatus
from app.modules.logininfor.dependencies import get_login_info_service
from app.modules.logininfor.exceptions import LoginInfoNotFound
from app.modules.logininfor.listing import LoginInfoCriteria
from app.modules.logininfor.service import LoginInfoView


def a_view(info_id: int = 1, **overrides: object) -> LoginInfoView:
    fields: dict[str, object] = {
        "id": info_id,
        "user_name": "admin",
        "client_key": "pc",
        "device_type": "pc",
        "status": "0",
        "ipaddr": "10.0.0.9",
        "login_location": "内网IP",
        "browser": "Chrome",
        "os": "macOS",
        "msg": "登录成功",
        "login_time": datetime(2026, 8, 5, 10, 30, 0),
    }
    fields.update(overrides)
    return LoginInfoView(**fields)  # type: ignore[arg-type]


class FakeLoginInfoService:
    def __init__(self) -> None:
        self.criteria: list[LoginInfoCriteria] = []
        self.pages: list[PageWindow] = []
        self.deleted: list[Sequence[int]] = []
        self.cleaned = 0

    async def list_logins(
        self, criteria: LoginInfoCriteria, page: PageWindow
    ) -> PageResult[LoginInfoView]:
        self.criteria.append(criteria)
        self.pages.append(page)
        return PageResult(records=[a_view()], total=1)

    async def delete(self, info_ids: Sequence[int]) -> None:
        if 404 in info_ids:
            raise LoginInfoNotFound(404)
        self.deleted.append(info_ids)

    async def clean(self) -> None:
        self.cleaned += 1


@pytest.fixture
def logs() -> Iterator[FakeLoginInfoService]:
    service = FakeLoginInfoService()
    app.dependency_overrides[get_login_info_service] = lambda: service
    app.dependency_overrides[get_super_admin] = lambda: object()

    yield service

    app.dependency_overrides.pop(get_login_info_service, None)
    app.dependency_overrides.pop(get_super_admin, None)


def test_the_list_returns_ruoyi_field_names(
    client: TestClient, v1_prefix: str, logs: FakeLoginInfoService
) -> None:
    response = client.get(f"{v1_prefix}/monitor/logininfor/list")

    assert response.status_code == 200
    assert response.json()["data"] == {
        "records": [
            {
                "infoId": 1,
                "userName": "admin",
                "clientKey": "pc",
                "deviceType": "pc",
                "status": "0",
                "ipaddr": "10.0.0.9",
                "loginLocation": "内网IP",
                "browser": "Chrome",
                "os": "macOS",
                "msg": "登录成功",
                "loginTime": "2026-08-05 10:30:00",
            }
        ],
        "total": 1,
        "current": 1,
        "size": 10,
    }


def test_the_list_passes_every_filter_through(
    client: TestClient, v1_prefix: str, logs: FakeLoginInfoService
) -> None:
    response = client.get(
        f"{v1_prefix}/monitor/logininfor/list",
        params={
            "ipaddr": "10.0.0",
            "userName": "admin",
            "status": "1",
            "params[beginTime]": "2026-08-01 00:00:00",
            "params[endTime]": "2026-08-31 23:59:59",
        },
    )

    assert response.status_code == 200, response.text
    assert logs.criteria == [
        LoginInfoCriteria(
            ipaddr="10.0.0",
            user_name="admin",
            status=LoginStatus.FAIL,
            logged_from=datetime(2026, 8, 1, 0, 0, 0),
            logged_to=datetime(2026, 8, 31, 23, 59, 59),
        )
    ]


def test_a_status_outside_the_two_known_values_is_refused(
    client: TestClient, v1_prefix: str, logs: FakeLoginInfoService
) -> None:
    """这一列只有 0 和 1，别的值筛出来永远是空，让它 422 比让它静默返回空好。"""
    response = client.get(f"{v1_prefix}/monitor/logininfor/list", params={"status": "9"})

    assert response.status_code == 422
    assert logs.criteria == []


def test_the_list_takes_the_ruoyi_paging_and_sorting_parameters(
    client: TestClient, v1_prefix: str, logs: FakeLoginInfoService
) -> None:
    response = client.get(
        f"{v1_prefix}/monitor/logininfor/list",
        params={"pageNum": 2, "pageSize": 5, "orderByColumn": "loginTime", "isAsc": "descending"},
    )

    assert response.status_code == 200
    assert logs.pages == [PageWindow(current=2, size=5)]
    assert logs.criteria[0].sort == (SortItem(field="loginTime", direction=SortDirection.DESC),)
    assert response.json()["data"]["current"] == 2


def test_a_column_the_query_cannot_sort_on_is_refused(
    client: TestClient, v1_prefix: str, logs: FakeLoginInfoService
) -> None:
    response = client.get(
        f"{v1_prefix}/monitor/logininfor/list",
        params={"orderByColumn": "msg", "isAsc": "asc"},
    )

    assert response.status_code == 422
    assert logs.criteria == []


def test_a_backwards_time_range_is_refused(
    client: TestClient, v1_prefix: str, logs: FakeLoginInfoService
) -> None:
    response = client.get(
        f"{v1_prefix}/monitor/logininfor/list",
        params={
            "params[beginTime]": "2026-08-31 00:00:00",
            "params[endTime]": "2026-08-01 00:00:00",
        },
    )

    assert response.status_code == 422
    assert logs.criteria == []


def test_the_ids_to_delete_come_comma_separated(
    client: TestClient, v1_prefix: str, logs: FakeLoginInfoService
) -> None:
    response = client.delete(f"{v1_prefix}/monitor/logininfor/1,2,3")

    assert response.status_code == 200
    assert logs.deleted == [[1, 2, 3]]


def test_an_id_that_is_not_a_number_never_reaches_the_use_case(
    client: TestClient, v1_prefix: str, logs: FakeLoginInfoService
) -> None:
    response = client.delete(f"{v1_prefix}/monitor/logininfor/1,abc")

    assert response.status_code == 422
    assert logs.deleted == []


def test_an_unknown_record_answers_404_with_a_fixed_sentence(
    client: TestClient, v1_prefix: str, logs: FakeLoginInfoService
) -> None:
    response = client.delete(f"{v1_prefix}/monitor/logininfor/404")

    assert response.status_code == 404
    assert response.json()["msg"] == "登录日志不存在"


def test_the_clean_path_is_not_taken_for_a_record_id(
    client: TestClient, v1_prefix: str, logs: FakeLoginInfoService
) -> None:
    response = client.delete(f"{v1_prefix}/monitor/logininfor/clean")

    assert response.status_code == 200
    assert (logs.cleaned, logs.deleted) == (1, [])
