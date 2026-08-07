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
from app.modules.auth.api.deps import get_super_admin
from app.modules.post.api.deps import get_post_labels, get_post_service
from app.modules.post.api.labels import PostLabels
from app.modules.post.listing import PostCriteria
from app.modules.post.service import PostView
from app.shared.enums import Status

ADMIN_ID = 1
EXPORT_HEADER = [
    "岗位序号",
    "部门id",
    "岗位编码",
    "岗位名称",
    "类别编码",
    "岗位排序",
    "状态",
    "备注",
    "创建时间",
]


def a_view(post_id: int = 2, **overrides: object) -> PostView:
    fields: dict[str, object] = {
        "id": post_id,
        "dept_id": 100,
        "post_code": "ceo",
        "post_name": "董事长",
        "post_category": "管理",
        "post_sort": 1,
        "status": Status.DISABLED,
        "remark": "备注",
        "created_at": datetime(2026, 8, 1, 8, 0, tzinfo=UTC),
        "dept_name": "研发部",
    }
    fields.update(overrides)
    return PostView(**fields)  # type: ignore[arg-type]


class Session:
    user_id = ADMIN_ID
    tenant_id = "000000"


class FakePostService:
    """只提供导出这一条用得上的方法。"""

    def __init__(self, pages: Sequence[list[PostView]]) -> None:
        self.pages = pages
        self.criteria: list[PostCriteria] = []

    async def iter_export_pages(self, criteria: PostCriteria) -> AsyncIterator[list[PostView]]:
        self.criteria.append(criteria)
        for page in self.pages:
            yield page


def labels() -> PostLabels:
    return PostLabels(status={"0": "正常", "1": "停用"})


def override(service: FakePostService) -> None:
    app.dependency_overrides[get_post_service] = lambda: service
    app.dependency_overrides[get_super_admin] = Session
    app.dependency_overrides[get_post_labels] = labels


@pytest.fixture
def posts() -> Iterator[FakePostService]:
    service = FakePostService([[a_view()]])
    override(service)

    yield service

    app.dependency_overrides.clear()


def rows_of(content: bytes) -> list[list]:
    return list(load_workbook(BytesIO(content)).get_sheet_by_index(0).iter_rows())


def test_export_returns_a_spreadsheet_not_an_envelope(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    response = client.post(f"{v1_prefix}/system/post/export")

    assert response.status_code == 200
    assert response.headers["content-type"] == XLSX_MEDIA_TYPE
    assert "filename*=UTF-8''" in response.headers["content-disposition"]


def test_export_headers_are_the_contract(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    response = client.post(f"{v1_prefix}/system/post/export")

    assert rows_of(response.content)[0] == EXPORT_HEADER


def test_export_writes_the_status_label_not_the_raw_code(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    response = client.post(f"{v1_prefix}/system/post/export")

    row = rows_of(response.content)[1]
    assert row[:6] == [2, 100, "ceo", "董事长", "管理", 1]
    assert row[6] == "停用"


def test_export_leaves_out_the_column_ruoyi_does_not_export(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    """`deptName` 在 RuoYi 那边没标 @ExcelProperty，不该出现在文件里。"""
    header = rows_of(client.post(f"{v1_prefix}/system/post/export").content)[0]

    assert "部门名称" not in header
    assert "deptName" not in header


def test_export_takes_the_same_filters_as_the_list(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    client.post(
        f"{v1_prefix}/system/post/export", params={"postName": "董事", "status": "0", "deptId": 100}
    )

    assert posts.criteria[0].post_name == "董事"
    assert posts.criteria[0].status == Status.NORMAL
    assert posts.criteria[0].dept_id == 100


def test_export_walks_every_page(client: TestClient, v1_prefix: str) -> None:
    override(FakePostService([[a_view(2)], [a_view(3, post_name="经理")]]))

    response = client.post(f"{v1_prefix}/system/post/export")

    assert [row[3] for row in rows_of(response.content)] == ["岗位名称", "董事长", "经理"]
    app.dependency_overrides.clear()


def test_paging_parameters_are_ignored_instead_of_refused(
    client: TestClient, v1_prefix: str
) -> None:
    """列表页和导出复用同一套 query，前端还在带 current/size。

    收下不生效比 422 更重要：照旧带着分页参数的前端不该突然导不出东西。传了也仍然是全量，
    不是只导那一页。
    """
    override(FakePostService([[a_view(2)], [a_view(3, post_name="经理")]]))

    response = client.post(f"{v1_prefix}/system/post/export", params={"current": 2, "size": 1})

    app.dependency_overrides.clear()
    assert response.status_code == 200
    assert [row[3] for row in rows_of(response.content)] == ["岗位名称", "董事长", "经理"]


def test_export_does_not_advertise_paging_parameters(client: TestClient, v1_prefix: str) -> None:
    """Swagger 上不该出现填了不生效的分页参数，排序照旧要有。"""
    spec = client.get("/openapi.json").json()
    parameters = spec["paths"][f"{v1_prefix}/system/post/export"]["post"]["parameters"]

    names = {parameter["name"] for parameter in parameters}
    assert "orderByColumn" in names
    assert names.isdisjoint({"current", "size", "pageNum", "pageSize"})


def test_a_column_the_query_cannot_sort_on_is_refused(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/post/export", params={"orderByColumn": "remark", "isAsc": "asc"}
    )

    assert response.status_code == 422
    assert posts.criteria == []
