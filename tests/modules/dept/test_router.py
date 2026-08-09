"""部门管理接口：入参怎么解析、响应长什么样。用例本身在 test_service.py 里。"""

from collections.abc import Iterator
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.auth.dependencies import get_super_admin
from app.modules.dept.api.v1.schemas import DeptQuery
from app.modules.dept.dependencies import get_dept_admin_service, get_dept_service
from app.modules.dept.exceptions import DeptHasUsers, DeptNotFound
from app.modules.dept.listing import DeptCriteria
from app.modules.dept.service import DeptDraft, DeptTreeNode, DeptView
from app.shared.enums import Status


def a_view(dept_id: int = 101, **overrides: object) -> DeptView:
    fields: dict[str, object] = {
        "id": dept_id,
        "parent_id": 100,
        "ancestors": "0,100",
        "dept_name": "研发部",
        "dept_category": "rd",
        "order_num": 1,
        "leader": 1,
        "phone": "15888888888",
        "email": "rd@example.com",
        "status": Status.NORMAL,
        "created_at": datetime(2026, 8, 5, 10, 30, 0),
        "parent_name": None,
        "leader_name": "张三",
    }
    fields.update(overrides)
    return DeptView(**fields)  # type: ignore[arg-type]


class FakeDeptService:
    def __init__(self) -> None:
        self.criteria: list[DeptCriteria] = []
        self.excluded: list[int] = []
        self.option_ids: list[list[int] | None] = []
        self.fetched: list[int] = []

    async def list_depts(self, criteria: DeptCriteria) -> list[DeptView]:
        self.criteria.append(criteria)
        return [a_view()]

    async def list_excluding_subtree(self, dept_id: int) -> list[DeptView]:
        self.excluded.append(dept_id)
        return [a_view(100, parent_id=0, ancestors="0", dept_name="总部")]

    async def list_enabled(self, dept_ids: list[int] | None = None) -> list[DeptView]:
        self.option_ids.append(dept_ids)
        return [a_view()]

    async def tree(self, criteria: DeptCriteria) -> list[DeptTreeNode]:
        self.criteria.append(criteria)
        return [
            DeptTreeNode(
                id=100,
                parent_id=0,
                label="若依科技",
                weight=0,
                disabled=False,
                children=[
                    DeptTreeNode(id=101, parent_id=100, label="停用部门", weight=1, disabled=True)
                ],
            )
        ]

    async def get(self, dept_id: int) -> DeptView:
        self.fetched.append(dept_id)
        if dept_id == 999:
            raise DeptNotFound(dept_id)
        return a_view(dept_id, parent_name="总部")


class FakeDeptAdminService:
    def __init__(self) -> None:
        self.created: list[DeptDraft] = []
        self.updated: list[tuple[int, DeptDraft]] = []
        self.deleted: list[int] = []

    async def create(self, draft: DeptDraft) -> DeptView:
        self.created.append(draft)
        return a_view()

    async def update(self, dept_id: int, draft: DeptDraft) -> DeptView:
        self.updated.append((dept_id, draft))
        return a_view(dept_id)

    async def delete(self, dept_id: int) -> None:
        self.deleted.append(dept_id)
        if dept_id == 101:
            raise DeptHasUsers(dept_id)


@pytest.fixture
def depts() -> Iterator[FakeDeptService]:
    fake = FakeDeptService()
    app.dependency_overrides[get_super_admin] = lambda: object()
    app.dependency_overrides[get_dept_service] = lambda: fake

    yield fake

    app.dependency_overrides.pop(get_super_admin, None)
    app.dependency_overrides.pop(get_dept_service, None)


@pytest.fixture
def admin() -> Iterator[FakeDeptAdminService]:
    fake = FakeDeptAdminService()
    app.dependency_overrides[get_super_admin] = lambda: object()
    app.dependency_overrides[get_dept_admin_service] = lambda: fake

    yield fake

    app.dependency_overrides.pop(get_super_admin, None)
    app.dependency_overrides.pop(get_dept_admin_service, None)


def test_the_list_returns_the_ruoyi_dept_shape(
    client: TestClient, v1_prefix: str, depts: FakeDeptService
) -> None:
    response = client.get(f"{v1_prefix}/system/dept/list")

    assert response.status_code == 200
    assert response.json() == {
        "code": "0000",
        "msg": "ok",
        "data": [
            {
                "deptId": 101,
                "parentId": 100,
                "parentName": None,
                "ancestors": "0,100",
                "deptName": "研发部",
                "deptCategory": "rd",
                "orderNum": 1,
                "leader": 1,
                "leaderName": "张三",
                "phone": "15888888888",
                "email": "rd@example.com",
                "status": "0",
                "createTime": "2026-08-05 10:30:00",
                "children": [],
            }
        ],
    }


def test_the_list_passes_the_ruoyi_filters_through(
    client: TestClient, v1_prefix: str, depts: FakeDeptService
) -> None:
    response = client.get(
        f"{v1_prefix}/system/dept/list",
        params={
            "deptName": "若依",
            "deptCategory": "company",
            "status": "0",
            "belongDeptId": 100,
            "params[beginTime]": "2026-08-01T00:00:00Z",
            "params[endTime]": "2026-08-31T23:59:59Z",
        },
    )

    assert response.status_code == 200
    criteria = depts.criteria[0]
    assert criteria.dept_name == "若依"
    assert criteria.dept_category == "company"
    assert criteria.status is Status.NORMAL
    assert criteria.belong_dept_id == 100
    assert criteria.created_from == datetime(2026, 8, 1)
    assert criteria.created_to == datetime(2026, 8, 31, 23, 59, 59)


def test_the_exclude_route_reaches_the_use_case_with_the_node_id(
    client: TestClient, v1_prefix: str, depts: FakeDeptService
) -> None:
    """`/list/exclude/101` 不能被 `/{dept_id}` 抢走，否则这里回的是详情。"""
    response = client.get(f"{v1_prefix}/system/dept/list/exclude/101")

    assert response.status_code == 200
    assert depts.excluded == [101]
    assert [row["deptId"] for row in response.json()["data"]] == [100]


def test_dept_tree_returns_the_hutool_tree_shape(
    client: TestClient, v1_prefix: str, depts: FakeDeptService
) -> None:
    response = client.get(f"{v1_prefix}/system/dept/deptTree")

    assert response.status_code == 200
    assert response.json()["data"] == [
        {
            "id": 100,
            "parentId": 0,
            "label": "若依科技",
            "weight": 0,
            "disabled": False,
            "children": [
                {"id": 101, "parentId": 100, "label": "停用部门", "weight": 1, "disabled": True}
            ],
        }
    ]


def test_the_option_list_without_ids_asks_for_every_department(
    client: TestClient, v1_prefix: str, depts: FakeDeptService
) -> None:
    response = client.get(f"{v1_prefix}/system/dept/optionselect")

    assert response.status_code == 200
    assert depts.option_ids == [None]


def test_the_option_list_accepts_comma_separated_ids(
    client: TestClient, v1_prefix: str, depts: FakeDeptService
) -> None:
    response = client.get(f"{v1_prefix}/system/dept/optionselect", params={"deptIds": "100,101"})

    assert response.status_code == 200
    assert depts.option_ids == [[100, 101]]


def test_the_option_list_accepts_a_repeated_parameter(
    client: TestClient, v1_prefix: str, depts: FakeDeptService
) -> None:
    """Spring 的 `Long[]` 两种写法都收，前端两种都出现过。"""
    response = client.get(f"{v1_prefix}/system/dept/optionselect?deptIds=100&deptIds=101")

    assert response.status_code == 200
    assert depts.option_ids == [[100, 101]]


def test_a_malformed_option_id_is_rejected_before_the_use_case(
    client: TestClient, v1_prefix: str, depts: FakeDeptService
) -> None:
    response = client.get(f"{v1_prefix}/system/dept/optionselect", params={"deptIds": "abc"})

    assert response.status_code == 422
    assert depts.option_ids == []


def test_the_detail_route_carries_the_parent_name(
    client: TestClient, v1_prefix: str, depts: FakeDeptService
) -> None:
    response = client.get(f"{v1_prefix}/system/dept/101")

    assert response.status_code == 200
    assert response.json()["data"]["parentName"] == "总部"


def test_an_unknown_department_becomes_a_404(
    client: TestClient, v1_prefix: str, depts: FakeDeptService
) -> None:
    response = client.get(f"{v1_prefix}/system/dept/999")

    assert response.status_code == 404
    assert response.json() == {"code": "404", "msg": "部门不存在", "data": None}


def test_creating_a_department_maps_the_body_onto_the_draft(
    client: TestClient, v1_prefix: str, admin: FakeDeptAdminService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/dept",
        json={
            "parentId": 100,
            "deptName": "研发部",
            "deptCategory": "rd",
            "orderNum": 1,
            "leader": 1,
            "phone": "15888888888",
            "email": "rd@example.com",
            "status": "0",
        },
    )

    assert response.status_code == 201
    assert response.json()["msg"] == "新增成功"
    assert admin.created == [
        DeptDraft(
            dept_name="研发部",
            order_num=1,
            parent_id=100,
            dept_category="rd",
            leader=1,
            phone="15888888888",
            email="rd@example.com",
            status=Status.NORMAL,
        )
    ]


def test_a_malformed_email_never_reaches_the_use_case(
    client: TestClient, v1_prefix: str, admin: FakeDeptAdminService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/dept",
        json={"parentId": 100, "deptName": "研发部", "orderNum": 1, "email": "不是邮箱"},
    )

    assert response.status_code == 422
    assert admin.created == []


def test_updating_a_department_takes_its_id_from_the_body(
    client: TestClient, v1_prefix: str, admin: FakeDeptAdminService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/dept",
        json={"deptId": 101, "parentId": 100, "deptName": "平台研发", "orderNum": 2},
    )

    assert response.status_code == 200
    assert response.json()["msg"] == "修改成功"
    dept_id, draft = admin.updated[0]
    assert (dept_id, draft.dept_name, draft.order_num) == (101, "平台研发", 2)


def test_deleting_a_department_reports_success(
    client: TestClient, v1_prefix: str, admin: FakeDeptAdminService
) -> None:
    response = client.delete(f"{v1_prefix}/system/dept/102")

    assert response.status_code == 200
    assert response.json() == {"code": "0000", "msg": "删除成功", "data": None}
    assert admin.deleted == [102]


def test_a_department_that_still_has_users_becomes_a_409(
    client: TestClient, v1_prefix: str, admin: FakeDeptAdminService
) -> None:
    response = client.delete(f"{v1_prefix}/system/dept/101")

    assert response.status_code == 409
    assert response.json() == {"code": "409", "msg": "部门下存在用户，不允许操作", "data": None}


def test_dept_query_rejects_a_reversed_time_range() -> None:
    with pytest.raises(ValueError, match="开始时间不能晚于结束时间"):
        DeptQuery(
            **{
                "params[beginTime]": "2026-08-02T00:00:00Z",
                "params[endTime]": "2026-08-01T00:00:00Z",
            }
        )
