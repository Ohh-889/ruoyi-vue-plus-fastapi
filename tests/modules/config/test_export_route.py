"""导出接口。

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
from app.modules.config.api.deps import get_config_labels, get_config_service
from app.modules.config.api.labels import ConfigLabels
from app.modules.config.constants import ConfigType
from app.modules.config.listing import ConfigCriteria
from app.modules.config.service import ConfigView

EXPORT_HEADER = ["参数主键", "参数名称", "参数键名", "参数键值", "系统内置", "备注", "创建时间"]


def a_view(config_id: int = 3, **overrides: object) -> ConfigView:
    fields: dict[str, object] = {
        "id": config_id,
        "config_name": "账号初始密码",
        "config_key": "sys.user.initPassword",
        "config_value": "123456",
        "config_type": ConfigType.BUILTIN,
        "remark": "初始化密码",
        "created_at": datetime(2026, 8, 1, 8, 0, tzinfo=UTC),
    }
    fields.update(overrides)
    return ConfigView(**fields)  # type: ignore[arg-type]


class FakeConfigService:
    """只提供导出这一条用得上的方法。"""

    def __init__(self, pages: Sequence[list[ConfigView]]) -> None:
        self.pages = pages
        self.criteria: list[ConfigCriteria] = []

    async def iter_export_pages(self, criteria: ConfigCriteria) -> AsyncIterator[list[ConfigView]]:
        self.criteria.append(criteria)
        for page in self.pages:
            yield page


class Session:
    user_id = 1
    tenant_id = "000000"


def override(service: FakeConfigService) -> None:
    app.dependency_overrides[get_config_service] = lambda: service
    app.dependency_overrides[get_super_admin] = Session
    app.dependency_overrides[get_config_labels] = lambda: ConfigLabels(
        yes_no={"Y": "是", "N": "否"}
    )


@pytest.fixture
def configs() -> Iterator[FakeConfigService]:
    service = FakeConfigService([[a_view()]])
    override(service)

    yield service

    app.dependency_overrides.clear()


def rows_of(content: bytes) -> list[list]:
    return list(load_workbook(BytesIO(content)).get_sheet_by_index(0).iter_rows())


def test_the_export_returns_a_spreadsheet_not_an_envelope(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    response = client.post(f"{v1_prefix}/system/config/export")

    assert response.status_code == 200
    assert response.headers["content-type"] == XLSX_MEDIA_TYPE
    assert "filename*=UTF-8''" in response.headers["content-disposition"]


def test_the_export_headers_are_the_contract(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    response = client.post(f"{v1_prefix}/system/config/export")

    assert rows_of(response.content)[0] == EXPORT_HEADER


def test_the_builtin_flag_is_written_as_a_label(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    """RuoYi 那边是 @ExcelDictFormat(dictType = "sys_yes_no")，导的是"是"不是 Y。"""
    row = rows_of(client.post(f"{v1_prefix}/system/config/export").content)[1]

    assert row[:5] == [3, "账号初始密码", "sys.user.initPassword", "123456", "是"]


def test_the_export_takes_the_same_filters_as_the_list(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    client.post(f"{v1_prefix}/system/config/export", params={"configKey": "sys.user"})

    assert configs.criteria[0].config_key == "sys.user"


def test_the_export_walks_every_page(client: TestClient, v1_prefix: str) -> None:
    override(FakeConfigService([[a_view(3)], [a_view(4, config_name="注册开关")]]))

    response = client.post(f"{v1_prefix}/system/config/export")

    assert [row[1] for row in rows_of(response.content)] == ["参数名称", "账号初始密码", "注册开关"]
    app.dependency_overrides.clear()


def test_paging_parameters_are_ignored_instead_of_refused(
    client: TestClient, v1_prefix: str
) -> None:
    """列表页和导出复用同一套筛选项，前端还在带 current/size。

    收下不生效比 422 更重要：照旧带着分页参数的前端不该突然导不出东西。传了也仍然是全量，
    不是只导那一页。
    """
    override(FakeConfigService([[a_view(3)], [a_view(4, config_name="注册开关")]]))

    response = client.post(f"{v1_prefix}/system/config/export", params={"current": 2, "size": 1})

    app.dependency_overrides.clear()
    assert response.status_code == 200
    assert [row[1] for row in rows_of(response.content)] == ["参数名称", "账号初始密码", "注册开关"]


def test_the_export_does_not_advertise_paging_parameters(
    client: TestClient, v1_prefix: str
) -> None:
    """Swagger 上不该出现填了不生效的分页参数，排序照旧要有。"""
    spec = client.get("/openapi.json").json()

    names = {
        parameter["name"]
        for parameter in spec["paths"][f"{v1_prefix}/system/config/export"]["post"]["parameters"]
    }
    assert "orderByColumn" in names
    assert names.isdisjoint({"current", "size", "pageNum", "pageSize"})


def test_the_list_endpoint_still_advertises_paging(client: TestClient, v1_prefix: str) -> None:
    """拆 filter / list 是为了让导出别画分页，列表那条不能跟着丢。"""
    spec = client.get("/openapi.json").json()

    names = {
        parameter["name"]
        for parameter in spec["paths"][f"{v1_prefix}/system/config/list"]["get"]["parameters"]
    }
    assert {"current", "size", "pageNum", "pageSize"} <= names
