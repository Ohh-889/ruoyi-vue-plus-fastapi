"""字典接口：入参怎么解析、响应长什么样。用例本身在 test_service.py 里。"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.core.operlog import OperLogRoute
from app.core.pagination import PageResult, PageWindow, SortDirection, SortItem
from app.main import app
from app.modules.auth.dependencies import get_current_session, get_super_admin
from app.modules.dict.api.deps import get_dict_data_service, get_dict_type_service
from app.modules.dict.api.v1.routes import router as dict_router
from app.modules.dict.constants import YesNo
from app.modules.dict.exceptions import DictDataNotFound, DictTypeNotFound
from app.modules.dict.listing import DictDataCriteria, DictTypeCriteria
from app.modules.dict.service import (
    DictDataDraft,
    DictDataView,
    DictTypeDraft,
    DictTypeView,
)


def a_type_view(dict_id: int = 1, **overrides: object) -> DictTypeView:
    fields: dict[str, object] = {
        "id": dict_id,
        "dict_name": "系统开关",
        "dict_type": "sys_normal_disable",
        "remark": "系统开关列表",
        "created_at": datetime(2026, 8, 5, 10, 30, 0),
    }
    fields.update(overrides)
    return DictTypeView(**fields)  # type: ignore[arg-type]


def a_data_view(dict_code: int = 1, **overrides: object) -> DictDataView:
    fields: dict[str, object] = {
        "id": dict_code,
        "dict_sort": 1,
        "dict_label": "正常",
        "dict_value": "0",
        "dict_type": "sys_normal_disable",
        "css_class": None,
        "list_class": "primary",
        "is_default": YesNo.YES,
        "remark": "正常状态",
        "created_at": datetime(2026, 8, 5, 10, 30, 0),
    }
    fields.update(overrides)
    return DictDataView(**fields)  # type: ignore[arg-type]


class FakeDictTypeService:
    def __init__(self) -> None:
        self.criteria: list[DictTypeCriteria] = []
        self.pages: list[PageWindow] = []
        self.created: list[DictTypeDraft] = []
        self.updated: list[tuple[int, DictTypeDraft]] = []
        self.deleted: list[Sequence[int]] = []
        self.refreshed = 0

    async def list_types(
        self, criteria: DictTypeCriteria, page: PageWindow
    ) -> PageResult[DictTypeView]:
        self.criteria.append(criteria)
        self.pages.append(page)
        return PageResult(records=[a_type_view()], total=1)

    async def all_types(self) -> list[DictTypeView]:
        return [a_type_view()]

    async def get_type(self, dict_id: int) -> DictTypeView:
        if dict_id != 1:
            raise DictTypeNotFound(dict_id)
        return a_type_view(dict_id)

    async def create_type(self, draft: DictTypeDraft) -> DictTypeView:
        self.created.append(draft)
        return a_type_view()

    async def update_type(self, dict_id: int, draft: DictTypeDraft) -> DictTypeView:
        self.updated.append((dict_id, draft))
        return a_type_view(dict_id)

    async def delete_types(self, dict_ids: Sequence[int]) -> None:
        self.deleted.append(dict_ids)

    async def refresh_cache(self) -> None:
        self.refreshed += 1


class FakeDictDataService:
    def __init__(self) -> None:
        self.criteria: list[DictDataCriteria] = []
        self.types_asked: list[str] = []
        self.created: list[DictDataDraft] = []
        self.updated: list[tuple[int, DictDataDraft]] = []
        self.deleted: list[Sequence[int]] = []

    async def list_data(
        self, criteria: DictDataCriteria, page: PageWindow
    ) -> PageResult[DictDataView]:
        self.criteria.append(criteria)
        return PageResult(records=[a_data_view()], total=1)

    async def data_of_type(self, dict_type: str) -> list[DictDataView]:
        self.types_asked.append(dict_type)
        return [] if dict_type == "sys_unknown" else [a_data_view()]

    async def get_data(self, dict_code: int) -> DictDataView:
        if dict_code != 1:
            raise DictDataNotFound(dict_code)
        return a_data_view(dict_code)

    async def create_data(self, draft: DictDataDraft) -> DictDataView:
        self.created.append(draft)
        return a_data_view()

    async def update_data(self, dict_code: int, draft: DictDataDraft) -> DictDataView:
        self.updated.append((dict_code, draft))
        return a_data_view(dict_code)

    async def delete_data(self, dict_codes: Sequence[int]) -> None:
        self.deleted.append(dict_codes)


@pytest.fixture
def dict_types() -> Iterator[FakeDictTypeService]:
    service = FakeDictTypeService()
    app.dependency_overrides[get_dict_type_service] = lambda: service
    app.dependency_overrides[get_super_admin] = lambda: object()

    yield service

    app.dependency_overrides.clear()


@pytest.fixture
def dict_data() -> Iterator[FakeDictDataService]:
    service = FakeDictDataService()
    app.dependency_overrides[get_dict_data_service] = lambda: service
    app.dependency_overrides[get_super_admin] = lambda: object()
    app.dependency_overrides[get_current_session] = lambda: object()

    yield service

    app.dependency_overrides.clear()


def test_every_dict_route_still_collects_operation_logs() -> None:
    """两个子路由合并成一个之后，route_class 不能丢——丢了写接口照样 200，只是不进日志。"""

    def walk(router: object) -> Iterator[object]:
        for route in router.routes:  # type: ignore[attr-defined]
            inner = getattr(route, "original_router", None)
            if inner is None:
                yield route
            else:
                yield from walk(inner)

    routes = list(walk(dict_router))

    assert len(routes) == 15
    assert all(isinstance(route, OperLogRoute) for route in routes)


def test_the_type_list_returns_ruoyi_field_names(
    client: TestClient, v1_prefix: str, dict_types: FakeDictTypeService
) -> None:
    response = client.get(f"{v1_prefix}/system/dict/type/list")

    assert response.status_code == 200
    record = response.json()["data"]["records"][0]
    assert record == {
        "dictId": 1,
        "dictName": "系统开关",
        "dictType": "sys_normal_disable",
        "remark": "系统开关列表",
        "createTime": "2026-08-05 10:30:00",
    }


def test_the_type_list_passes_filters_and_sorting_through(
    client: TestClient, v1_prefix: str, dict_types: FakeDictTypeService
) -> None:
    response = client.get(
        f"{v1_prefix}/system/dict/type/list",
        params={
            "dictName": "开关",
            "dictType": "sys_",
            "pageNum": 2,
            "pageSize": 5,
            "orderByColumn": "dictName",
            "isAsc": "desc",
        },
    )

    assert response.status_code == 200
    assert dict_types.criteria[0].dict_name == "开关"
    assert dict_types.criteria[0].dict_type == "sys_"
    assert dict_types.criteria[0].sort == (
        SortItem(field="dictName", direction=SortDirection.DESC),
    )
    assert dict_types.pages[0] == PageWindow(current=2, size=5)


def test_an_unsupported_sort_column_is_refused(
    client: TestClient, v1_prefix: str, dict_types: FakeDictTypeService
) -> None:
    response = client.get(
        f"{v1_prefix}/system/dict/type/list",
        params={"orderByColumn": "remark", "isAsc": "asc"},
    )

    assert response.status_code == 422


def test_the_option_list_is_not_wrapped_in_a_page(
    client: TestClient, v1_prefix: str, dict_types: FakeDictTypeService
) -> None:
    response = client.get(f"{v1_prefix}/system/dict/type/optionselect")

    assert response.status_code == 200
    assert [row["dictType"] for row in response.json()["data"]] == ["sys_normal_disable"]


def test_creating_a_type_answers_201(
    client: TestClient, v1_prefix: str, dict_types: FakeDictTypeService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/dict/type",
        json={"dictName": "用户性别", "dictType": "sys_user_sex"},
    )

    assert response.status_code == 201
    assert dict_types.created == [DictTypeDraft(dict_name="用户性别", dict_type="sys_user_sex")]


def test_a_type_name_that_breaks_the_naming_rule_is_refused(
    client: TestClient, v1_prefix: str, dict_types: FakeDictTypeService
) -> None:
    """大写和连字符都不行：前端拿这个字符串当对象的 key 用。"""
    response = client.post(
        f"{v1_prefix}/system/dict/type",
        json={"dictName": "用户性别", "dictType": "Sys-User-Sex"},
    )

    assert response.status_code == 422
    assert dict_types.created == []


def test_deleting_takes_a_comma_separated_list(
    client: TestClient, v1_prefix: str, dict_types: FakeDictTypeService
) -> None:
    response = client.delete(f"{v1_prefix}/system/dict/type/1,2,3")

    assert response.status_code == 200
    assert dict_types.deleted == [[1, 2, 3]]


def test_refresh_cache_is_not_read_as_a_dict_id(
    client: TestClient, v1_prefix: str, dict_types: FakeDictTypeService
) -> None:
    """固定路径声明在 `/{dict_ids}` 之前，反过来的话这一条会 422。"""
    response = client.delete(f"{v1_prefix}/system/dict/type/refreshCache")

    assert response.status_code == 200
    assert dict_types.refreshed == 1
    assert dict_types.deleted == []


def test_a_missing_type_maps_to_404(
    client: TestClient, v1_prefix: str, dict_types: FakeDictTypeService
) -> None:
    response = client.get(f"{v1_prefix}/system/dict/type/404")

    assert response.status_code == 404
    assert response.json()["msg"] == "字典类型不存在"


def test_the_data_list_returns_ruoyi_field_names(
    client: TestClient, v1_prefix: str, dict_data: FakeDictDataService
) -> None:
    response = client.get(f"{v1_prefix}/system/dict/data/list")

    assert response.status_code == 200
    record = response.json()["data"]["records"][0]
    assert record == {
        "dictCode": 1,
        "dictSort": 1,
        "dictLabel": "正常",
        "dictValue": "0",
        "dictType": "sys_normal_disable",
        "cssClass": None,
        "listClass": "primary",
        "isDefault": "Y",
        "remark": "正常状态",
        "createTime": "2026-08-05 10:30:00",
    }


def test_reading_by_type_is_not_read_as_a_dict_code(
    client: TestClient, v1_prefix: str, dict_data: FakeDictDataService
) -> None:
    response = client.get(f"{v1_prefix}/system/dict/data/type/sys_normal_disable")

    assert response.status_code == 200
    assert dict_data.types_asked == ["sys_normal_disable"]
    assert [row["dictLabel"] for row in response.json()["data"]] == ["正常"]


def test_a_type_nobody_configured_answers_an_empty_list(
    client: TestClient, v1_prefix: str, dict_data: FakeDictDataService
) -> None:
    """前端拿它渲染下拉框，一个还没配数据的类型不该让整个页面报错。"""
    response = client.get(f"{v1_prefix}/system/dict/data/type/sys_unknown")

    assert response.status_code == 200
    assert response.json()["data"] == []


def test_creating_data_defaults_the_optional_columns(
    client: TestClient, v1_prefix: str, dict_data: FakeDictDataService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/dict/data",
        json={"dictType": "sys_user_sex", "dictLabel": "男", "dictValue": "0"},
    )

    assert response.status_code == 201
    assert dict_data.created == [
        DictDataDraft(
            dict_type="sys_user_sex",
            dict_label="男",
            dict_value="0",
            dict_sort=0,
            css_class=None,
            list_class=None,
            is_default=YesNo.NO,
            remark=None,
        )
    ]


def test_an_unknown_default_flag_is_refused(
    client: TestClient, v1_prefix: str, dict_data: FakeDictDataService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/dict/data",
        json={
            "dictType": "sys_user_sex",
            "dictLabel": "男",
            "dictValue": "0",
            "isDefault": "maybe",
        },
    )

    assert response.status_code == 422
    assert dict_data.created == []


def test_updating_data_carries_the_code_from_the_body(
    client: TestClient, v1_prefix: str, dict_data: FakeDictDataService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/dict/data",
        json={
            "dictCode": 7,
            "dictType": "sys_normal_disable",
            "dictLabel": "停用",
            "dictValue": "1",
            "dictSort": 2,
        },
    )

    assert response.status_code == 200
    assert dict_data.updated[0][0] == 7


def test_a_missing_data_row_maps_to_404(
    client: TestClient, v1_prefix: str, dict_data: FakeDictDataService
) -> None:
    response = client.get(f"{v1_prefix}/system/dict/data/404")

    assert response.status_code == 404
    assert response.json()["msg"] == "字典数据不存在"
