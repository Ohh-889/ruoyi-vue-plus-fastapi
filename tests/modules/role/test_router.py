"""角色管理接口：入参怎么解析、响应长什么样。用例本身在 test_service.py 里。

字段名和路径是和前端的契约，这个文件盯的就是它们别被改掉。
"""

from collections.abc import Collection, Iterator, Sequence
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.core.pagination import PageResult, PageWindow, SortDirection, SortItem
from app.main import app
from app.modules.auth.dependencies import get_current_session
from app.modules.dept.service import DeptTreeNode
from app.modules.oss.dependencies import get_oss_service
from app.modules.role.api.deps import get_role_admin_service, get_role_service
from app.modules.role.constants import DataScope
from app.modules.role.exceptions import RoleNotFound
from app.modules.role.listing import RoleCriteria
from app.modules.role.service import DataScopeDraft, RoleDeptTree, RoleDraft, RoleView
from app.modules.user.dependencies import get_user_service
from app.modules.user.listing import UserListFilter, UserListItem
from app.shared.enums import Status
from tests.conftest import grant

ADMIN_ID = 1


def a_view(role_id: int = 2, **overrides: object) -> RoleView:
    fields: dict[str, object] = {
        "id": role_id,
        "role_name": "运维",
        "role_key": "ops",
        "role_sort": 3,
        "data_scope": DataScope.ALL,
        "menu_check_strictly": True,
        "dept_check_strictly": True,
        "status": Status.NORMAL,
        "remark": "备注",
        "created_at": datetime(2026, 8, 5, 10, 30, 0),
    }
    fields.update(overrides)
    return RoleView(**fields)  # type: ignore[arg-type]


def a_user_item(user_id: int = 7, *, avatar: int | None = None) -> UserListItem:
    return UserListItem(
        id=user_id,
        tenant_id="000000",
        dept_id=100,
        username="alice",
        nickname="爱丽丝",
        user_type="sys_user",
        email="alice@example.com",
        phone="13800000000",
        sex="0",
        avatar=avatar,
        status=Status.NORMAL,
        login_ip=None,
        login_date=None,
        remark=None,
        created_at=datetime(2026, 8, 5, 10, 30, 0),
        dept_name="研发部",
    )


class FakeRoleService:
    def __init__(self) -> None:
        self.criteria: list[RoleCriteria] = []
        self.pages: list[PageWindow] = []
        self.options_asked: list[Sequence[int] | None] = []
        self.dept_trees: list[int] = []

    async def list_roles(self, criteria: RoleCriteria, page: PageWindow) -> PageResult[RoleView]:
        self.criteria.append(criteria)
        self.pages.append(page)
        return PageResult(records=[a_view()], total=1)

    async def options(self, role_ids: Sequence[int] | None) -> list[RoleView]:
        self.options_asked.append(role_ids)
        return [a_view()]

    async def get(self, role_id: int) -> RoleView:
        if role_id != 2:
            raise RoleNotFound(role_id)
        return a_view(role_id)

    async def dept_tree(self, role_id: int) -> RoleDeptTree:
        self.dept_trees.append(role_id)
        return RoleDeptTree(
            checked_keys=[101],
            depts=[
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
            ],
        )


class FakeRoleAdminService:
    def __init__(self) -> None:
        self.created: list[RoleDraft] = []
        self.updated: list[tuple[int, RoleDraft]] = []
        self.scoped: list[tuple[int, DataScopeDraft]] = []
        self.statuses: list[tuple[int, Status]] = []
        self.deleted: list[Sequence[int]] = []
        self.assigned: list[tuple[int, Sequence[int], int]] = []
        self.unassigned: list[tuple[int, Sequence[int], int]] = []

    async def create(self, draft: RoleDraft) -> RoleView:
        self.created.append(draft)
        return a_view()

    async def update(self, role_id: int, draft: RoleDraft) -> RoleView:
        self.updated.append((role_id, draft))
        return a_view(role_id)

    async def set_data_scope(self, role_id: int, draft: DataScopeDraft) -> RoleView:
        self.scoped.append((role_id, draft))
        return a_view(role_id, data_scope=draft.data_scope)

    async def change_status(self, role_id: int, status: Status) -> RoleView:
        self.statuses.append((role_id, status))
        return a_view(role_id, status=status)

    async def delete(self, role_ids: Sequence[int]) -> None:
        self.deleted.append(role_ids)

    async def assign_users(
        self, role_id: int, user_ids: Sequence[int], *, operator_id: int
    ) -> None:
        self.assigned.append((role_id, user_ids, operator_id))

    async def unassign_users(
        self, role_id: int, user_ids: Sequence[int], *, operator_id: int
    ) -> None:
        self.unassigned.append((role_id, user_ids, operator_id))


class FakeUserService:
    def __init__(self) -> None:
        self.filters: list[UserListFilter] = []
        self.windows: list[PageWindow] = []
        # 穿梭框回的那一行。要验头像怎么出去的用例自己换掉它。
        self.item = a_user_item()

    async def list_users(
        self, criteria: UserListFilter, window: PageWindow
    ) -> PageResult[UserListItem]:
        self.filters.append(criteria)
        self.windows.append(window)
        return PageResult(records=[self.item], total=1)


class FakeOssService:
    """文件库的替身。把头像 id 换成地址只用得到这一个方法。"""

    def __init__(self) -> None:
        self.asked: list[list[int]] = []

    async def urls_of(self, oss_ids: Collection[int]) -> dict[int, str]:
        self.asked.append(sorted(oss_ids))
        return {oss_id: f"https://cdn.test/{oss_id}.png" for oss_id in oss_ids}


class Session:
    """`SuperAdminDep` 换成它，端点只用得到 user_id。"""

    user_id = ADMIN_ID


@pytest.fixture
def roles() -> Iterator[FakeRoleService]:
    service = FakeRoleService()
    app.dependency_overrides[get_role_service] = lambda: service
    grant()

    yield service

    app.dependency_overrides.pop(get_role_service, None)
    app.dependency_overrides.pop(get_current_session, None)


@pytest.fixture
def admin() -> Iterator[FakeRoleAdminService]:
    service = FakeRoleAdminService()
    app.dependency_overrides[get_role_admin_service] = lambda: service
    grant()

    yield service

    app.dependency_overrides.pop(get_role_admin_service, None)
    app.dependency_overrides.pop(get_current_session, None)


@pytest.fixture
def files() -> Iterator[FakeOssService]:
    service = FakeOssService()
    app.dependency_overrides[get_oss_service] = lambda: service

    yield service

    app.dependency_overrides.pop(get_oss_service, None)


@pytest.fixture
def users() -> Iterator[FakeUserService]:
    service = FakeUserService()
    app.dependency_overrides[get_user_service] = lambda: service
    grant()

    yield service

    app.dependency_overrides.pop(get_user_service, None)
    app.dependency_overrides.pop(get_current_session, None)


def test_the_list_returns_ruoyi_field_names(
    client: TestClient, v1_prefix: str, roles: FakeRoleService
) -> None:
    response = client.get(
        f"{v1_prefix}/system/role/list",
        params={"roleName": "运", "roleKey": "ops", "status": "0"},
    )

    assert response.status_code == 200
    assert roles.criteria == [RoleCriteria(role_name="运", role_key="ops", status=Status.NORMAL)]
    assert response.json()["data"] == {
        "records": [
            {
                "roleId": 2,
                "roleName": "运维",
                "roleKey": "ops",
                "roleSort": 3,
                "dataScope": "1",
                "menuCheckStrictly": True,
                "deptCheckStrictly": True,
                "status": "0",
                "remark": "备注",
                "createTime": "2026-08-05 10:30:00",
                "flag": False,
                "superAdmin": False,
            }
        ],
        "total": 1,
        "current": 1,
        "size": 10,
    }


def test_the_list_takes_the_ruoyi_paging_and_sorting_parameters(
    client: TestClient, v1_prefix: str, roles: FakeRoleService
) -> None:
    response = client.get(
        f"{v1_prefix}/system/role/list",
        params={"pageNum": 2, "pageSize": 5, "orderByColumn": "roleSort", "isAsc": "desc"},
    )

    assert response.status_code == 200
    assert roles.pages == [PageWindow(current=2, size=5)]
    assert roles.criteria[0].sort == (SortItem(field="roleSort", direction=SortDirection.DESC),)
    assert response.json()["data"]["current"] == 2


def test_a_column_the_query_cannot_sort_on_is_refused(
    client: TestClient, v1_prefix: str, roles: FakeRoleService
) -> None:
    response = client.get(
        f"{v1_prefix}/system/role/list", params={"orderByColumn": "remark", "isAsc": "asc"}
    )

    assert response.status_code == 422
    assert roles.criteria == []


def test_the_dropdown_takes_the_ids_repeated_or_comma_separated(
    client: TestClient, v1_prefix: str, roles: FakeRoleService
) -> None:
    comma = client.get(f"{v1_prefix}/system/role/optionselect", params={"roleIds": "1,2"})
    repeated = client.get(f"{v1_prefix}/system/role/optionselect?roleIds=1&roleIds=2")

    assert comma.status_code == 200
    assert repeated.status_code == 200
    assert roles.options_asked == [(1, 2), (1, 2)]


def test_the_dropdown_without_ids_asks_for_all_of_them(
    client: TestClient, v1_prefix: str, roles: FakeRoleService
) -> None:
    response = client.get(f"{v1_prefix}/system/role/optionselect")

    assert response.status_code == 200
    assert roles.options_asked == [None]


def test_a_malformed_id_list_never_reaches_the_use_case(
    client: TestClient, v1_prefix: str, roles: FakeRoleService
) -> None:
    response = client.get(f"{v1_prefix}/system/role/optionselect", params={"roleIds": "1,abc"})

    assert response.status_code == 422
    assert roles.options_asked == []


def test_an_unknown_role_answers_404(
    client: TestClient, v1_prefix: str, roles: FakeRoleService
) -> None:
    response = client.get(f"{v1_prefix}/system/role/404")

    assert response.status_code == 404
    assert response.json() == {"code": "404", "msg": "角色不存在", "data": None}


def test_a_fixed_path_is_not_taken_for_a_role_id(
    client: TestClient, v1_prefix: str, roles: FakeRoleService
) -> None:
    """固定路径都声明在 /{role_id} 前面，list 不能被当成角色 id。"""
    assert client.get(f"{v1_prefix}/system/role/list").status_code == 200
    assert client.get(f"{v1_prefix}/system/role/optionselect").status_code == 200


def test_a_created_role_answers_201_with_the_stored_row(
    client: TestClient, v1_prefix: str, admin: FakeRoleAdminService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/role",
        json={
            "roleName": "运维",
            "roleKey": "ops",
            "roleSort": 3,
            "menuCheckStrictly": True,
            "deptCheckStrictly": True,
            "status": "0",
            "remark": "备注",
            "menuIds": [100, 101],
        },
    )

    assert response.status_code == 201
    assert admin.created[0] == RoleDraft(
        role_name="运维",
        role_key="ops",
        role_sort=3,
        data_scope=DataScope.ALL,
        menu_check_strictly=True,
        dept_check_strictly=True,
        status=Status.NORMAL,
        remark="备注",
        menu_ids=(100, 101),
    )
    assert response.json()["msg"] == "新增成功"
    assert response.json()["data"]["roleId"] == 2


def test_a_role_without_a_name_is_refused(
    client: TestClient, v1_prefix: str, admin: FakeRoleAdminService
) -> None:
    response = client.post(f"{v1_prefix}/system/role", json={"roleKey": "ops", "roleSort": 3})

    assert response.status_code == 422
    assert admin.created == []


def test_an_edited_role_takes_its_id_from_the_body(
    client: TestClient, v1_prefix: str, admin: FakeRoleAdminService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/role",
        json={
            "roleId": 2,
            "roleName": "运维组",
            "roleKey": "ops",
            "roleSort": 4,
            "menuIds": [100],
        },
    )

    assert response.status_code == 200
    assert admin.updated[0][0] == 2
    assert admin.updated[0][1].role_name == "运维组"
    assert admin.updated[0][1].menu_ids == (100,)
    assert response.json()["msg"] == "修改成功"


def test_an_edit_without_an_id_is_refused(
    client: TestClient, v1_prefix: str, admin: FakeRoleAdminService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/role", json={"roleName": "运维", "roleKey": "ops", "roleSort": 3}
    )

    assert response.status_code == 422
    assert admin.updated == []


def test_the_data_scope_endpoint_passes_the_departments_through(
    client: TestClient, v1_prefix: str, admin: FakeRoleAdminService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/role/dataScope",
        json={"roleId": 2, "dataScope": "2", "deptCheckStrictly": False, "deptIds": [100, 101]},
    )

    assert response.status_code == 200
    expected = DataScopeDraft(
        data_scope=DataScope.CUSTOM, dept_check_strictly=False, dept_ids=(100, 101)
    )
    assert admin.scoped == [(2, expected)]
    assert response.json()["data"]["dataScope"] == "2"


def test_the_status_endpoint_only_carries_the_id_and_the_status(
    client: TestClient, v1_prefix: str, admin: FakeRoleAdminService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/role/changeStatus", json={"roleId": 2, "status": "1"}
    )

    assert response.status_code == 200
    assert admin.statuses == [(2, Status.DISABLED)]
    assert response.json()["data"]["status"] == "1"


def test_a_delete_takes_a_comma_separated_path(
    client: TestClient, v1_prefix: str, admin: FakeRoleAdminService
) -> None:
    response = client.delete(f"{v1_prefix}/system/role/1,2,3")

    assert response.status_code == 200
    assert admin.deleted == [[1, 2, 3]]
    assert response.json()["msg"] == "删除成功"


def test_a_malformed_delete_path_never_reaches_the_use_case(
    client: TestClient, v1_prefix: str, admin: FakeRoleAdminService
) -> None:
    response = client.delete(f"{v1_prefix}/system/role/1,abc")

    assert response.status_code == 422
    assert admin.deleted == []


def test_the_department_tree_carries_the_checked_keys_and_the_tree(
    client: TestClient, v1_prefix: str, roles: FakeRoleService
) -> None:
    response = client.get(f"{v1_prefix}/system/role/deptTree/2")

    assert response.status_code == 200
    assert roles.dept_trees == [2]
    assert response.json()["data"] == {
        "checkedKeys": [101],
        "depts": [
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
        ],
    }


def test_the_allocated_list_asks_for_the_users_inside_the_role(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    response = client.get(
        f"{v1_prefix}/system/role/authUser/allocatedList",
        params={"roleId": 2, "userName": "ali", "phonenumber": "138"},
    )

    assert response.status_code == 200
    assert users.filters[0].in_role == 2
    assert users.filters[0].not_in_role is None
    assert users.filters[0].username == "ali"
    assert users.filters[0].phone == "138"
    assert response.json()["data"]["records"][0]["userName"] == "alice"


def test_the_transfer_box_shows_the_avatar_as_an_address(
    client: TestClient, v1_prefix: str, users: FakeUserService, files: FakeOssService
) -> None:
    """这两条不过 user 模块的加载器，地址得本模块自己备，漏了这一页就 500。"""
    users.item = a_user_item(avatar=901)

    response = client.get(f"{v1_prefix}/system/role/authUser/allocatedList", params={"roleId": 2})

    assert response.status_code == 200
    assert response.json()["data"]["records"][0]["avatar"] == "https://cdn.test/901.png"
    assert files.asked == [[901]]


def test_the_unallocated_list_asks_for_the_users_outside_the_role(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    response = client.get(f"{v1_prefix}/system/role/authUser/unallocatedList", params={"roleId": 2})

    assert response.status_code == 200
    assert users.filters[0].in_role is None
    assert users.filters[0].not_in_role == 2


def test_the_allocated_list_needs_a_role(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    response = client.get(f"{v1_prefix}/system/role/authUser/allocatedList")

    assert response.status_code == 422
    assert users.filters == []


def test_cancelling_one_user_takes_the_pair_from_the_body(
    client: TestClient, v1_prefix: str, admin: FakeRoleAdminService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/role/authUser/cancel", json={"userId": 7, "roleId": 2}
    )

    assert response.status_code == 200
    assert admin.unassigned == [(2, [7], ADMIN_ID)]
    assert response.json()["msg"] == "取消授权成功"


def test_the_batch_endpoints_take_their_ids_from_the_query_string(
    client: TestClient, v1_prefix: str, admin: FakeRoleAdminService
) -> None:
    """RuoYi 这两条走的是 @RequestParam，参数在查询串上而不是请求体里。"""
    selected = client.put(
        f"{v1_prefix}/system/role/authUser/selectAll", params={"roleId": 2, "userIds": "7,8"}
    )
    cancelled = client.put(
        f"{v1_prefix}/system/role/authUser/cancelAll?roleId=2&userIds=7&userIds=8"
    )

    assert selected.status_code == 200
    assert cancelled.status_code == 200
    assert admin.assigned == [(2, (7, 8), ADMIN_ID)]
    assert admin.unassigned == [(2, (7, 8), ADMIN_ID)]


def test_a_malformed_batch_id_never_reaches_the_use_case(
    client: TestClient, v1_prefix: str, admin: FakeRoleAdminService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/role/authUser/selectAll", params={"roleId": 2, "userIds": "7,abc"}
    )

    assert response.status_code == 422
    assert admin.assigned == []
