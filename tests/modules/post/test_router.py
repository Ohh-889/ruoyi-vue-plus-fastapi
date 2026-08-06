"""岗位管理接口：入参怎么解析、响应长什么样。用例本身在 test_service.py 里。"""

from collections.abc import Iterator, Sequence
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.core.pagination import PageResult, PageWindow, SortDirection, SortItem
from app.main import app
from app.modules.auth.api.deps import get_super_admin
from app.modules.dept.dependencies import get_dept_service
from app.modules.dept.listing import DeptCriteria
from app.modules.dept.service import DeptTreeNode
from app.modules.post.api.deps import get_post_service
from app.modules.post.exceptions import PostNotFound
from app.modules.post.listing import PostCriteria
from app.modules.post.service import PostDraft, PostView
from app.shared.enums import Status


def a_view(post_id: int = 1, **overrides: object) -> PostView:
    fields: dict[str, object] = {
        "id": post_id,
        "dept_id": 100,
        "post_code": "ceo",
        "post_name": "董事长",
        "post_category": "A",
        "post_sort": 1,
        "status": Status.NORMAL,
        "remark": "备注",
        "created_at": datetime(2026, 8, 5, 10, 30, 0),
        "dept_name": "研发部",
    }
    fields.update(overrides)
    return PostView(**fields)  # type: ignore[arg-type]


class FakePostService:
    def __init__(self) -> None:
        self.criteria: list[PostCriteria] = []
        self.pages: list[PageWindow] = []
        self.options_asked: list[tuple[int | None, Sequence[int]]] = []
        self.created: list[PostDraft] = []
        self.updated: list[tuple[int, PostDraft]] = []
        self.deleted: list[Sequence[int]] = []

    async def list_posts(self, criteria: PostCriteria, page: PageWindow) -> PageResult[PostView]:
        self.criteria.append(criteria)
        self.pages.append(page)
        return PageResult(records=[a_view()], total=1)

    async def options(self, *, dept_id: int | None, post_ids: Sequence[int]) -> list[PostView]:
        self.options_asked.append((dept_id, post_ids))
        return [a_view()]

    async def get(self, post_id: int) -> PostView:
        if post_id != 1:
            raise PostNotFound(post_id)
        return a_view(post_id)

    async def create(self, draft: PostDraft) -> PostView:
        self.created.append(draft)
        return a_view()

    async def update(self, post_id: int, draft: PostDraft) -> PostView:
        self.updated.append((post_id, draft))
        return a_view(post_id)

    async def delete(self, post_ids: Sequence[int]) -> None:
        self.deleted.append(post_ids)


class FakeDeptService:
    def __init__(self) -> None:
        self.criteria: list[DeptCriteria] = []

    async def tree(self, criteria: DeptCriteria) -> list[DeptTreeNode]:
        self.criteria.append(criteria)
        return [
            DeptTreeNode(
                id=100,
                parent_id=0,
                label="研发部",
                weight=1,
                disabled=False,
                children=[
                    DeptTreeNode(id=101, parent_id=100, label="后端组", weight=1, disabled=True)
                ],
            )
        ]


@pytest.fixture
def posts() -> Iterator[FakePostService]:
    service = FakePostService()
    app.dependency_overrides[get_post_service] = lambda: service
    app.dependency_overrides[get_super_admin] = lambda: object()

    yield service

    app.dependency_overrides.pop(get_post_service, None)
    app.dependency_overrides.pop(get_super_admin, None)


@pytest.fixture
def depts() -> Iterator[FakeDeptService]:
    service = FakeDeptService()
    app.dependency_overrides[get_dept_service] = lambda: service

    yield service

    app.dependency_overrides.pop(get_dept_service, None)


def test_the_list_returns_ruoyi_field_names(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    response = client.get(
        f"{v1_prefix}/system/post/list",
        params={"postName": "董事", "postCode": "ceo", "status": "0", "deptId": 100},
    )

    assert response.status_code == 200
    assert posts.criteria == [
        PostCriteria(
            post_code="ceo",
            post_category=None,
            post_name="董事",
            status=Status.NORMAL,
            dept_id=100,
            belong_dept_id=None,
        )
    ]
    assert response.json()["data"] == {
        "records": [
            {
                "postId": 1,
                "deptId": 100,
                "postCode": "ceo",
                "postName": "董事长",
                "postCategory": "A",
                "postSort": 1,
                "status": "0",
                "remark": "备注",
                "createTime": "2026-08-05 10:30:00",
                "deptName": "研发部",
            }
        ],
        "total": 1,
        "current": 1,
        "size": 10,
    }


def test_the_list_takes_the_ruoyi_paging_and_sorting_parameters(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    response = client.get(
        f"{v1_prefix}/system/post/list",
        params={"pageNum": 2, "pageSize": 5, "orderByColumn": "postSort", "isAsc": "desc"},
    )

    assert response.status_code == 200
    assert posts.pages == [PageWindow(current=2, size=5)]
    assert posts.criteria[0].sort == (SortItem(field="postSort", direction=SortDirection.DESC),)
    assert response.json()["data"]["current"] == 2


def test_a_column_the_query_cannot_sort_on_is_refused(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    response = client.get(
        f"{v1_prefix}/system/post/list",
        params={"orderByColumn": "remark", "isAsc": "asc"},
    )

    assert response.status_code == 422
    assert posts.criteria == []


def test_the_belonging_department_is_passed_through_as_its_own_filter(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    response = client.get(f"{v1_prefix}/system/post/list", params={"belongDeptId": 100})

    assert response.status_code == 200
    assert posts.criteria[0].dept_id is None
    assert posts.criteria[0].belong_dept_id == 100


def test_the_dropdown_takes_the_ids_repeated_or_comma_separated(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    comma = client.get(f"{v1_prefix}/system/post/optionselect", params={"postIds": "1,2"})
    repeated = client.get(f"{v1_prefix}/system/post/optionselect?postIds=1&postIds=2")

    assert comma.status_code == 200
    assert repeated.status_code == 200
    assert posts.options_asked == [(None, (1, 2)), (None, (1, 2))]


def test_the_dropdown_passes_the_department_on(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    response = client.get(f"{v1_prefix}/system/post/optionselect", params={"deptId": 100})

    assert response.status_code == 200
    assert posts.options_asked == [(100, ())]


def test_a_malformed_id_list_never_reaches_the_use_case(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    response = client.get(f"{v1_prefix}/system/post/optionselect", params={"postIds": "1,abc"})

    assert response.status_code == 422
    assert posts.options_asked == []


def test_the_department_tree_leaves_out_the_children_key_on_leaves(
    client: TestClient, v1_prefix: str, posts: FakePostService, depts: FakeDeptService
) -> None:
    response = client.get(f"{v1_prefix}/system/post/deptTree", params={"deptName": "研发"})

    assert response.status_code == 200
    assert depts.criteria == [DeptCriteria(dept_name="研发")]
    assert response.json()["data"] == [
        {
            "id": 100,
            "parentId": 0,
            "label": "研发部",
            "weight": 1,
            "disabled": False,
            "children": [
                {
                    "id": 101,
                    "parentId": 100,
                    "label": "后端组",
                    "weight": 1,
                    "disabled": True,
                }
            ],
        }
    ]


def test_an_unknown_post_answers_404(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    response = client.get(f"{v1_prefix}/system/post/404")

    assert response.status_code == 404
    assert response.json() == {"code": "404", "msg": "岗位不存在", "data": None}


def test_a_fixed_path_is_not_taken_for_a_post_id(
    client: TestClient, v1_prefix: str, posts: FakePostService, depts: FakeDeptService
) -> None:
    """固定路径都声明在 /{post_id} 前面，list 不能被当成岗位 id。"""
    assert client.get(f"{v1_prefix}/system/post/list").status_code == 200
    assert client.get(f"{v1_prefix}/system/post/optionselect").status_code == 200
    assert client.get(f"{v1_prefix}/system/post/deptTree").status_code == 200


def test_a_created_post_answers_201_with_the_stored_row(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/post",
        json={
            "deptId": 100,
            "postCode": "ceo",
            "postName": "董事长",
            "postCategory": "A",
            "postSort": 1,
            "remark": "备注",
        },
    )

    assert response.status_code == 201
    assert posts.created[0] == PostDraft(
        dept_id=100,
        post_code="ceo",
        post_name="董事长",
        post_sort=1,
        post_category="A",
        status=Status.NORMAL,
        remark="备注",
    )
    assert response.json()["msg"] == "新增成功"
    assert response.json()["data"]["postId"] == 1


def test_a_post_without_a_department_is_refused(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/post",
        json={"postCode": "ceo", "postName": "董事长", "postSort": 1},
    )

    assert response.status_code == 422
    assert posts.created == []


def test_an_edited_post_takes_its_id_from_the_body(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/post",
        json={
            "postId": 1,
            "deptId": 100,
            "postCode": "ceo",
            "postName": "总裁",
            "postSort": 2,
            "status": "1",
        },
    )

    assert response.status_code == 200
    assert posts.updated[0][0] == 1
    assert posts.updated[0][1].post_name == "总裁"
    assert posts.updated[0][1].status == Status.DISABLED
    assert response.json()["msg"] == "修改成功"


def test_an_edit_without_an_id_is_refused(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/post",
        json={"deptId": 100, "postCode": "ceo", "postName": "董事长", "postSort": 1},
    )

    assert response.status_code == 422
    assert posts.updated == []


def test_a_delete_takes_a_comma_separated_path(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    response = client.delete(f"{v1_prefix}/system/post/1,2,3")

    assert response.status_code == 200
    assert posts.deleted == [[1, 2, 3]]
    assert response.json()["msg"] == "删除成功"


def test_a_malformed_delete_path_never_reaches_the_use_case(
    client: TestClient, v1_prefix: str, posts: FakePostService
) -> None:
    response = client.delete(f"{v1_prefix}/system/post/1,abc")

    assert response.status_code == 422
    assert posts.deleted == []
