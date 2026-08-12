"""导出、导入、下载模板三条接口。

导出的响应不是 `R` 信封而是 xlsx 文件流，所以断言直接读回文件内容：表头和字段名一样是和
使用方的契约，改了要在这里失败。
"""

from collections.abc import AsyncIterator, Iterator, Sequence
from datetime import UTC, datetime
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from python_calamine import load_workbook
from xlsxwriter import Workbook

from app.config import Settings
from app.core.excel import XLSX_MEDIA_TYPE
from app.main import app
from app.modules.user.api.deps import get_user_admin_service, get_user_labels
from app.modules.user.api.labels import DictLabels, UserLabels
from app.modules.user.api.v1.routes import user_routes as routes_module
from app.modules.user.dependencies import get_user_service
from app.modules.user.listing import UserListFilter, UserListItem
from app.modules.user.service import ImportFailure, ImportTally, UserImport
from app.shared.enums import Status
from tests.conftest import grant

ADMIN_ID = 1
EXPORT_HEADER = [
    "用户序号",
    "登录名称",
    "用户名称",
    "部门名称",
    "用户邮箱",
    "手机号码",
    "用户性别",
    "帐号状态",
    "最后登录IP",
    "最后登录时间",
    "创建时间",
]
IMPORT_HEADER = ["登录名称", "用户名称", "用户邮箱", "手机号码", "用户性别", "帐号状态"]


def a_user_item(user_id: int = 3, **overrides: object) -> UserListItem:
    fields: dict[str, object] = {
        "id": user_id,
        "tenant_id": "000000",
        "dept_id": 108,
        "username": "alice",
        "nickname": "爱丽丝",
        "user_type": "sys_user",
        "email": "alice@example.com",
        "phone": "13800138000",
        "sex": "1",
        "avatar": None,
        "status": Status.NORMAL,
        "login_ip": "10.0.0.1",
        "login_date": datetime(2026, 8, 5, 8, 0, tzinfo=UTC),
        "remark": None,
        "created_at": datetime(2026, 8, 1, 8, 0, tzinfo=UTC),
        "dept_name": "研发部",
    }
    fields.update(overrides)
    return UserListItem(**fields)  # type: ignore[arg-type]


class Session:
    user_id = ADMIN_ID
    tenant_id = "000000"


class FakeUserService:
    """只提供导出这一条用得上的方法。"""

    def __init__(self, pages: Sequence[list[UserListItem]]) -> None:
        self.pages = pages
        self.filters: list[UserListFilter] = []

    async def iter_export_pages(
        self, criteria: UserListFilter
    ) -> AsyncIterator[list[UserListItem]]:
        self.filters.append(criteria)
        for page in self.pages:
            yield page


class FakeUserAdminService:
    """导入用。`refusals` 里的账号名当成落库失败。"""

    def __init__(self, refusals: Sequence[str] = ()) -> None:
        self.refusals = set(refusals)
        self.imported: list[tuple[str, list[UserImport], bool]] = []

    async def import_users(
        self, tenant_id: str, rows: Sequence[UserImport], *, update_support: bool
    ) -> ImportTally:
        self.imported.append((tenant_id, list(rows), update_support))
        tally = ImportTally()
        for row in rows:
            if row.draft.username in self.refusals:
                failure = ImportFailure(row.number, "账号名已被占用")
                tally = tally.merge(ImportTally(failures=(failure,)))
            else:
                tally = tally.merge(ImportTally(created=1))
        return tally


def labels() -> UserLabels:
    return UserLabels(
        sex=DictLabels(
            to_label={"0": "男", "1": "女", "2": "未知"},
            to_value={"男": "0", "女": "1", "未知": "2"},
        ),
        status=DictLabels(to_label={"0": "正常", "1": "停用"}, to_value={"正常": "0", "停用": "1"}),
    )


@pytest.fixture
def users() -> Iterator[FakeUserService]:
    service = FakeUserService([[a_user_item()]])
    app.dependency_overrides[get_user_service] = lambda: service
    grant()
    app.dependency_overrides[get_user_labels] = labels

    yield service

    app.dependency_overrides.clear()


@pytest.fixture
def admin() -> Iterator[FakeUserAdminService]:
    service = FakeUserAdminService()
    app.dependency_overrides[get_user_admin_service] = lambda: service
    grant()
    app.dependency_overrides[get_user_labels] = labels

    yield service

    app.dependency_overrides.clear()


def rows_of(content: bytes) -> list[list]:
    return list(load_workbook(BytesIO(content)).get_sheet_by_index(0).iter_rows())


def an_import_file(
    rows: Sequence[Sequence[object]], header: Sequence[str] = IMPORT_HEADER
) -> bytes:
    buffer = BytesIO()
    book = Workbook(buffer, {"in_memory": True})
    sheet = book.add_worksheet("用户数据")
    for index, value in enumerate(header):
        sheet.write(0, index, value)
    for offset, row in enumerate(rows, start=1):
        for index, value in enumerate(row):
            if value is not None:
                sheet.write(offset, index, value)
    book.close()
    return buffer.getvalue()


def upload(content: bytes, **data: object) -> dict:
    return {
        "files": {
            "file": ("users.xlsx", content, XLSX_MEDIA_TYPE),
        },
        "data": data,
    }


def test_export_returns_a_spreadsheet_not_an_envelope(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    response = client.post(f"{v1_prefix}/system/user/export")

    assert response.status_code == 200
    assert response.headers["content-type"] == XLSX_MEDIA_TYPE
    assert "filename*=UTF-8''" in response.headers["content-disposition"]


def test_export_headers_are_the_contract(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    response = client.post(f"{v1_prefix}/system/user/export")

    assert rows_of(response.content)[0] == EXPORT_HEADER


def test_export_writes_dict_labels_not_raw_codes(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    response = client.post(f"{v1_prefix}/system/user/export")

    row = rows_of(response.content)[1]
    assert row[:4] == [3, "alice", "爱丽丝", "研发部"]
    assert row[6:8] == ["女", "正常"]


def test_export_takes_the_same_filters_as_the_list(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    client.post(f"{v1_prefix}/system/user/export", params={"userName": "ali", "status": "0"})

    assert users.filters[0].username == "ali"
    assert users.filters[0].status == Status.NORMAL


def test_export_walks_every_page(client: TestClient, v1_prefix: str) -> None:
    service = FakeUserService([[a_user_item(3)], [a_user_item(4, username="bob")]])
    app.dependency_overrides[get_user_service] = lambda: service
    grant()
    app.dependency_overrides[get_user_labels] = labels

    response = client.post(f"{v1_prefix}/system/user/export")

    assert [row[1] for row in rows_of(response.content)] == ["登录名称", "alice", "bob"]
    app.dependency_overrides.clear()


def test_paging_parameters_are_ignored_instead_of_refused(
    client: TestClient, v1_prefix: str
) -> None:
    """列表页和导出复用同一套 query，前端还在带 current/size。

    收下不生效比 422 更重要：照旧带着分页参数的前端不该突然导不出东西。传了也仍然是全量，
    不是只导那一页。
    """
    service = FakeUserService([[a_user_item(3)], [a_user_item(4, username="bob")]])
    app.dependency_overrides[get_user_service] = lambda: service
    grant()
    app.dependency_overrides[get_user_labels] = labels

    response = client.post(f"{v1_prefix}/system/user/export", params={"current": 2, "size": 1})

    app.dependency_overrides.clear()
    assert response.status_code == 200
    assert [row[1] for row in rows_of(response.content)] == ["登录名称", "alice", "bob"]


def test_export_does_not_advertise_paging_parameters(client: TestClient, v1_prefix: str) -> None:
    """Swagger 上不该出现填了不生效的分页参数，排序照旧要有。"""
    spec = client.get("/openapi.json").json()
    parameters = spec["paths"][f"{v1_prefix}/system/user/export"]["post"]["parameters"]

    names = {parameter["name"] for parameter in parameters}
    assert "orderByColumn" in names
    assert names.isdisjoint({"current", "size", "pageNum", "pageSize"})


def test_the_template_carries_the_headers_and_no_data(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    response = client.post(f"{v1_prefix}/system/user/importTemplate")

    assert rows_of(response.content) == [IMPORT_HEADER]


def test_importing_creates_the_rows_and_reports_the_counts(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    content = an_import_file([["bob", "鲍勃", None, None, "男", "正常"]])

    response = client.post(f"{v1_prefix}/system/user/importData", **upload(content))

    assert response.json()["data"] == {
        "total": 1,
        "created": 1,
        "updated": 0,
        "failed": 0,
        "failures": [],
    }


def test_imported_rows_arrive_as_drafts_with_labels_translated_back(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    content = an_import_file([["bob", "鲍勃", "bob@example.com", "13800138001", "男", "停用"]])

    client.post(f"{v1_prefix}/system/user/importData", **upload(content))

    draft = admin.imported[0][1][0].draft
    assert (draft.username, draft.sex, draft.status) == ("bob", "0", "1")
    assert (draft.email, draft.phone) == ("bob@example.com", "13800138001")


def test_an_imported_email_is_normalized_like_the_form(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    """表格里手打的地址大小写最乱，不归一的话同一个邮箱换个写法就能再建一个账号。"""
    content = an_import_file([["bob", "鲍勃", "  Bob@Example.COM  ", None, "男", "正常"]])

    client.post(f"{v1_prefix}/system/user/importData", **upload(content))

    assert admin.imported[0][1][0].draft.email == "bob@example.com"


def test_raw_codes_are_accepted_as_well_as_labels(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    content = an_import_file([["bob", "鲍勃", None, None, "0", "1"]])

    client.post(f"{v1_prefix}/system/user/importData", **upload(content))

    draft = admin.imported[0][1][0].draft
    assert (draft.sex, draft.status) == ("0", "1")


def test_a_bad_row_is_reported_with_its_line_number_and_column(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    content = an_import_file(
        [["bob", "鲍勃", None, None, "男", "正常"], ["carol", "卡罗", None, None, "男男", "正常"]]
    )

    response = client.post(f"{v1_prefix}/system/user/importData", **upload(content))

    data = response.json()["data"]
    assert data["created"] == 1
    assert data["failures"] == [{"row": 3, "message": "用户性别：不是有效取值：男男"}]


def test_rows_the_service_refuses_land_in_the_same_failure_list(
    client: TestClient, v1_prefix: str
) -> None:
    service = FakeUserAdminService(refusals={"bob"})
    app.dependency_overrides[get_user_admin_service] = lambda: service
    grant()
    app.dependency_overrides[get_user_labels] = labels
    content = an_import_file([["bob", "鲍勃", None, None, "男", "正常"]])

    response = client.post(f"{v1_prefix}/system/user/importData", **upload(content))

    assert response.json()["data"]["failures"] == [{"row": 2, "message": "账号名已被占用"}]
    app.dependency_overrides.clear()


def test_update_support_is_passed_through(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    content = an_import_file([["bob", "鲍勃", None, None, "男", "正常"]])

    client.post(f"{v1_prefix}/system/user/importData", **upload(content, updateSupport="true"))

    assert admin.imported[0][2] is True


def test_a_file_missing_a_column_is_rejected_before_any_row_is_touched(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    content = an_import_file([["bob", "鲍勃"]], header=["登录名称", "用户名称"])

    response = client.post(f"{v1_prefix}/system/user/importData", **upload(content))

    assert response.status_code == 400
    assert "用户邮箱" in response.json()["msg"]
    assert admin.imported == []


def test_a_file_that_is_not_a_spreadsheet_is_rejected(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    response = client.post(f"{v1_prefix}/system/user/importData", **upload(b"just text"))

    assert response.status_code == 400
    assert admin.imported == []


def test_an_oversized_upload_is_refused_before_parsing(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService, monkeypatch
) -> None:
    monkeypatch.setattr(routes_module, "get_settings", lambda: Settings(excel_import_max_size=1))
    content = an_import_file([["bob", "鲍勃", None, None, "男", "正常"]])

    response = client.post(f"{v1_prefix}/system/user/importData", **upload(content))

    assert response.status_code == 413
    assert admin.imported == []
