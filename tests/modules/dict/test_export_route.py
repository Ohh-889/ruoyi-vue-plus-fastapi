"""两个导出接口。

响应不是 `R` 信封而是 xlsx 文件流，所以断言直接读回文件内容：表头和字段名一样是和使用方的
契约，改了要在这里失败。
"""

from collections.abc import AsyncIterator, Iterator, Sequence
from datetime import UTC, datetime
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from python_calamine import load_workbook

from app.core.excel import XLSX_MEDIA_TYPE
from app.main import app
from app.modules.auth.dependencies import get_super_admin
from app.modules.dict.api.deps import (
    get_dict_data_service,
    get_dict_labels,
    get_dict_type_service,
)
from app.modules.dict.api.labels import DictLabels
from app.modules.dict.constants import YesNo
from app.modules.dict.listing import DictDataCriteria, DictTypeCriteria
from app.modules.dict.service import DictDataView, DictTypeView

ADMIN_ID = 1
TYPE_EXPORT_HEADER = ["字典主键", "字典名称", "字典类型", "备注", "创建时间"]
DATA_EXPORT_HEADER = [
    "字典编码",
    "字典排序",
    "字典标签",
    "字典键值",
    "字典类型",
    "是否默认",
    "备注",
    "创建时间",
]


def a_type_view(dict_id: int = 3, **overrides: object) -> DictTypeView:
    fields: dict[str, object] = {
        "id": dict_id,
        "dict_name": "系统开关",
        "dict_type": "sys_normal_disable",
        "remark": "系统开关列表",
        "created_at": datetime(2026, 8, 1, 8, 0, tzinfo=UTC),
    }
    fields.update(overrides)
    return DictTypeView(**fields)  # type: ignore[arg-type]


def a_data_view(dict_code: int = 6, **overrides: object) -> DictDataView:
    fields: dict[str, object] = {
        "id": dict_code,
        "dict_sort": 1,
        "dict_label": "正常",
        "dict_value": "0",
        "dict_type": "sys_normal_disable",
        "css_class": "el-check-tag",
        "list_class": "primary",
        "is_default": YesNo.YES,
        "remark": "正常状态",
        "created_at": datetime(2026, 8, 1, 8, 0, tzinfo=UTC),
    }
    fields.update(overrides)
    return DictDataView(**fields)  # type: ignore[arg-type]


class Session:
    user_id = ADMIN_ID
    tenant_id = "000000"


class FakeDictTypeService:
    """只提供导出这一条用得上的方法。"""

    def __init__(self, pages: Sequence[list[DictTypeView]]) -> None:
        self.pages = pages
        self.criteria: list[DictTypeCriteria] = []

    async def iter_export_pages(
        self, criteria: DictTypeCriteria
    ) -> AsyncIterator[list[DictTypeView]]:
        self.criteria.append(criteria)
        for page in self.pages:
            yield page


class FakeDictDataService:
    def __init__(self, pages: Sequence[list[DictDataView]]) -> None:
        self.pages = pages
        self.criteria: list[DictDataCriteria] = []

    async def iter_export_pages(
        self, criteria: DictDataCriteria
    ) -> AsyncIterator[list[DictDataView]]:
        self.criteria.append(criteria)
        for page in self.pages:
            yield page


def labels() -> DictLabels:
    return DictLabels(yes_no={"Y": "是", "N": "否"})


def override_types(service: FakeDictTypeService) -> None:
    app.dependency_overrides[get_dict_type_service] = lambda: service
    app.dependency_overrides[get_super_admin] = Session


def override_data(service: FakeDictDataService) -> None:
    app.dependency_overrides[get_dict_data_service] = lambda: service
    app.dependency_overrides[get_super_admin] = Session
    app.dependency_overrides[get_dict_labels] = labels


@pytest.fixture
def dict_types() -> Iterator[FakeDictTypeService]:
    service = FakeDictTypeService([[a_type_view()]])
    override_types(service)

    yield service

    app.dependency_overrides.clear()


@pytest.fixture
def dict_data() -> Iterator[FakeDictDataService]:
    service = FakeDictDataService([[a_data_view()]])
    override_data(service)

    yield service

    app.dependency_overrides.clear()


def rows_of(content: bytes) -> list[list]:
    return list(load_workbook(BytesIO(content)).get_sheet_by_index(0).iter_rows())


def test_type_export_returns_a_spreadsheet_not_an_envelope(
    client: TestClient, v1_prefix: str, dict_types: FakeDictTypeService
) -> None:
    response = client.post(f"{v1_prefix}/system/dict/type/export")

    assert response.status_code == 200
    assert response.headers["content-type"] == XLSX_MEDIA_TYPE
    assert "filename*=UTF-8''" in response.headers["content-disposition"]


def test_type_export_headers_are_the_contract(
    client: TestClient, v1_prefix: str, dict_types: FakeDictTypeService
) -> None:
    response = client.post(f"{v1_prefix}/system/dict/type/export")

    assert rows_of(response.content)[0] == TYPE_EXPORT_HEADER
    assert rows_of(response.content)[1][:3] == [3, "系统开关", "sys_normal_disable"]


def test_type_export_takes_the_same_filters_as_the_list(
    client: TestClient, v1_prefix: str, dict_types: FakeDictTypeService
) -> None:
    client.post(f"{v1_prefix}/system/dict/type/export", params={"dictName": "开关"})

    assert dict_types.criteria[0].dict_name == "开关"


def test_export_is_not_read_as_a_dict_id(
    client: TestClient, v1_prefix: str, dict_types: FakeDictTypeService
) -> None:
    """`/export` 是 POST，删除那条是 DELETE /{dict_ids}，两条不会互相抢。"""
    response = client.post(f"{v1_prefix}/system/dict/type/export")

    assert response.status_code == 200


def test_data_export_headers_are_the_contract(
    client: TestClient, v1_prefix: str, dict_data: FakeDictDataService
) -> None:
    response = client.post(f"{v1_prefix}/system/dict/data/export")

    assert rows_of(response.content)[0] == DATA_EXPORT_HEADER


def test_data_export_writes_the_default_flag_as_a_label(
    client: TestClient, v1_prefix: str, dict_data: FakeDictDataService
) -> None:
    """RuoYi 那边是 @ExcelDictFormat(dictType = "sys_yes_no")，导的是"是"不是 Y。"""
    row = rows_of(client.post(f"{v1_prefix}/system/dict/data/export").content)[1]

    assert row[:6] == [6, 1, "正常", "0", "sys_normal_disable", "是"]


def test_data_export_leaves_out_the_columns_ruoyi_does_not_export(
    client: TestClient, v1_prefix: str, dict_data: FakeDictDataService
) -> None:
    """`cssClass` 和 `listClass` 在 RuoYi 那边没标 @ExcelProperty，不该出现在文件里。"""
    header = rows_of(client.post(f"{v1_prefix}/system/dict/data/export").content)[0]

    assert "样式属性" not in header
    assert "表格回显样式" not in header


def test_data_export_takes_the_same_filters_as_the_list(
    client: TestClient, v1_prefix: str, dict_data: FakeDictDataService
) -> None:
    client.post(
        f"{v1_prefix}/system/dict/data/export",
        params={"dictType": "sys_normal_disable", "dictLabel": "正"},
    )

    assert dict_data.criteria[0].dict_type == "sys_normal_disable"
    assert dict_data.criteria[0].dict_label == "正"


def test_data_export_walks_every_page(client: TestClient, v1_prefix: str) -> None:
    override_data(
        FakeDictDataService([[a_data_view(6)], [a_data_view(7, dict_label="停用", dict_value="1")]])
    )

    response = client.post(f"{v1_prefix}/system/dict/data/export")

    assert [row[2] for row in rows_of(response.content)] == ["字典标签", "正常", "停用"]
    app.dependency_overrides.clear()


def test_paging_parameters_are_ignored_instead_of_refused(
    client: TestClient, v1_prefix: str
) -> None:
    """列表页和导出复用同一套筛选项，前端还在带 current/size。

    收下不生效比 422 更重要：照旧带着分页参数的前端不该突然导不出东西。传了也仍然是全量，
    不是只导那一页。
    """
    override_data(
        FakeDictDataService([[a_data_view(6)], [a_data_view(7, dict_label="停用", dict_value="1")]])
    )

    response = client.post(f"{v1_prefix}/system/dict/data/export", params={"current": 2, "size": 1})

    app.dependency_overrides.clear()
    assert response.status_code == 200
    assert [row[2] for row in rows_of(response.content)] == ["字典标签", "正常", "停用"]


def test_neither_export_advertises_paging_parameters(client: TestClient, v1_prefix: str) -> None:
    """Swagger 上不该出现填了不生效的分页参数，排序照旧要有。"""
    spec = client.get("/openapi.json").json()

    for path in (f"{v1_prefix}/system/dict/type/export", f"{v1_prefix}/system/dict/data/export"):
        names = {parameter["name"] for parameter in spec["paths"][path]["post"]["parameters"]}
        assert "orderByColumn" in names, path
        assert names.isdisjoint({"current", "size", "pageNum", "pageSize"}), path


def test_the_list_endpoints_still_advertise_paging(client: TestClient, v1_prefix: str) -> None:
    """拆 filter / list 是为了让导出别画分页，列表那两条不能跟着丢。"""
    spec = client.get("/openapi.json").json()

    for path in (f"{v1_prefix}/system/dict/type/list", f"{v1_prefix}/system/dict/data/list"):
        names = {parameter["name"] for parameter in spec["paths"][path]["get"]["parameters"]}
        assert {"current", "size", "pageNum", "pageSize"} <= names, path


def test_a_column_the_query_cannot_sort_on_is_refused(
    client: TestClient, v1_prefix: str, dict_data: FakeDictDataService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/dict/data/export", params={"orderByColumn": "remark", "isAsc": "asc"}
    )

    assert response.status_code == 422
    assert dict_data.criteria == []
