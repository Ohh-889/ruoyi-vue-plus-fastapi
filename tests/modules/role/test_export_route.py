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
from app.modules.role.api.deps import get_role_labels, get_role_service
from app.modules.role.api.labels import RoleLabels
from app.modules.role.constants import DATA_SCOPE_LABELS, DataScope
from app.modules.role.listing import RoleCriteria
from app.modules.role.service import RoleView
from app.shared.enums import Status

ADMIN_ID = 1
EXPORT_HEADER = [
    "角色序号",
    "角色名称",
    "角色权限",
    "角色排序",
    "数据范围",
    "菜单树选择项是否关联显示",
    "部门树选择项是否关联显示",
    "角色状态",
    "备注",
    "创建时间",
]


def a_view(role_id: int = 2, **overrides: object) -> RoleView:
    fields: dict[str, object] = {
        "id": role_id,
        "role_name": "运维",
        "role_key": "ops",
        "role_sort": 3,
        "data_scope": DataScope.CUSTOM,
        "menu_check_strictly": True,
        "dept_check_strictly": False,
        "status": Status.DISABLED,
        "remark": "备注",
        "created_at": datetime(2026, 8, 1, 8, 0, tzinfo=UTC),
    }
    fields.update(overrides)
    return RoleView(**fields)  # type: ignore[arg-type]


class Session:
    user_id = ADMIN_ID
    tenant_id = "000000"


class FakeRoleService:
    """只提供导出这一条用得上的方法。"""

    def __init__(self, pages: Sequence[list[RoleView]]) -> None:
        self.pages = pages
        self.criteria: list[RoleCriteria] = []

    async def iter_export_pages(self, criteria: RoleCriteria) -> AsyncIterator[list[RoleView]]:
        self.criteria.append(criteria)
        for page in self.pages:
            yield page


def labels() -> RoleLabels:
    return RoleLabels(status={"0": "正常", "1": "停用"}, data_scope=DATA_SCOPE_LABELS)


def override(service: FakeRoleService) -> None:
    app.dependency_overrides[get_role_service] = lambda: service
    app.dependency_overrides[get_super_admin] = Session
    app.dependency_overrides[get_role_labels] = labels


@pytest.fixture
def roles() -> Iterator[FakeRoleService]:
    service = FakeRoleService([[a_view()]])
    override(service)

    yield service

    app.dependency_overrides.clear()


def rows_of(content: bytes) -> list[list]:
    return list(load_workbook(BytesIO(content)).get_sheet_by_index(0).iter_rows())


def test_export_returns_a_spreadsheet_not_an_envelope(
    client: TestClient, v1_prefix: str, roles: FakeRoleService
) -> None:
    response = client.post(f"{v1_prefix}/system/role/export")

    assert response.status_code == 200
    assert response.headers["content-type"] == XLSX_MEDIA_TYPE
    assert "filename*=UTF-8''" in response.headers["content-disposition"]


def test_export_headers_are_the_contract(
    client: TestClient, v1_prefix: str, roles: FakeRoleService
) -> None:
    response = client.post(f"{v1_prefix}/system/role/export")

    assert rows_of(response.content)[0] == EXPORT_HEADER


def test_export_writes_labels_not_raw_codes(
    client: TestClient, v1_prefix: str, roles: FakeRoleService
) -> None:
    response = client.post(f"{v1_prefix}/system/role/export")

    row = rows_of(response.content)[1]
    assert row[:4] == [2, "运维", "ops", 3]
    assert row[4] == "自定义数据权限"
    assert row[5:8] == [True, False, "停用"]


def test_export_leaves_out_the_columns_ruoyi_does_not_export(
    client: TestClient, v1_prefix: str, roles: FakeRoleService
) -> None:
    """`flag` 和 `superAdmin` 在 RuoYi 那边没标 @ExcelProperty，不该出现在文件里。"""
    header = rows_of(client.post(f"{v1_prefix}/system/role/export").content)[0]

    assert "flag" not in header
    assert "superAdmin" not in header


def test_export_takes_the_same_filters_as_the_list(
    client: TestClient, v1_prefix: str, roles: FakeRoleService
) -> None:
    client.post(f"{v1_prefix}/system/role/export", params={"roleName": "运", "status": "0"})

    assert roles.criteria[0].role_name == "运"
    assert roles.criteria[0].status == Status.NORMAL


def test_export_walks_every_page(client: TestClient, v1_prefix: str) -> None:
    override(FakeRoleService([[a_view(2)], [a_view(3, role_name="访客")]]))

    response = client.post(f"{v1_prefix}/system/role/export")

    assert [row[1] for row in rows_of(response.content)] == ["角色名称", "运维", "访客"]
    app.dependency_overrides.clear()


def test_paging_parameters_are_ignored_instead_of_refused(
    client: TestClient, v1_prefix: str
) -> None:
    """列表页和导出复用同一套 query，前端还在带 current/size。

    收下不生效比 422 更重要：照旧带着分页参数的前端不该突然导不出东西。传了也仍然是全量，
    不是只导那一页。
    """
    override(FakeRoleService([[a_view(2)], [a_view(3, role_name="访客")]]))

    response = client.post(f"{v1_prefix}/system/role/export", params={"current": 2, "size": 1})

    app.dependency_overrides.clear()
    assert response.status_code == 200
    assert [row[1] for row in rows_of(response.content)] == ["角色名称", "运维", "访客"]


def test_export_does_not_advertise_paging_parameters(client: TestClient, v1_prefix: str) -> None:
    """Swagger 上不该出现填了不生效的分页参数，排序照旧要有。"""
    spec = client.get("/openapi.json").json()
    parameters = spec["paths"][f"{v1_prefix}/system/role/export"]["post"]["parameters"]

    names = {parameter["name"] for parameter in parameters}
    assert "orderByColumn" in names
    assert names.isdisjoint({"current", "size", "pageNum", "pageSize"})


def test_a_column_the_query_cannot_sort_on_is_refused(
    client: TestClient, v1_prefix: str, roles: FakeRoleService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/role/export", params={"orderByColumn": "remark", "isAsc": "asc"}
    )

    assert response.status_code == 422
    assert roles.criteria == []
