"""用户管理接口：入参怎么解析、响应长什么样。用例本身在 test_service.py 里。

字段名和路径是和前端的契约，这个文件盯的就是它们别被改掉。
"""

from collections.abc import Collection, Iterator, Sequence
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.core.pagination import PageResult
from app.main import app
from app.modules.auth.api.deps import get_super_admin
from app.modules.dept.dependencies import get_dept_service
from app.modules.dept.listing import DeptCriteria
from app.modules.dept.service import DeptTreeNode
from app.modules.menu.api.deps import get_menu_service
from app.modules.post.api.deps import get_post_service
from app.modules.post.service import PostView
from app.modules.role.constants import DataScope
from app.modules.role.dependencies import get_role_service
from app.modules.role.service import AssignableRole, RoleView
from app.modules.user.api.deps import InfoCaller, get_info_caller, get_user_admin_service
from app.modules.user.api.v1.schemas import UserListQuery, UserResponse
from app.modules.user.constants import Sex
from app.modules.user.dependencies import get_user_service
from app.modules.user.exceptions import UserNotFound
from app.modules.user.listing import UserListFilter, UserListItem
from app.modules.user.service import UserDetail, UserDraft
from app.shared.enums import Status

ADMIN_ID = 1
TARGET_ID = 3


def a_user_item(user_id: int = TARGET_ID, **overrides: object) -> UserListItem:
    fields: dict[str, object] = {
        "id": user_id,
        "tenant_id": "000000",
        "dept_id": 108,
        "username": "alice",
        "nickname": "爱丽丝",
        "user_type": "sys_user",
        "email": "",
        "phone": "",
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


def a_role(role_id: int = 2, *, assigned: bool = False) -> AssignableRole:
    return AssignableRole(
        role=RoleView(
            id=role_id,
            role_name="运维",
            role_key="ops",
            role_sort=3,
            data_scope=DataScope.ALL,
            menu_check_strictly=True,
            dept_check_strictly=True,
            status=Status.NORMAL,
            remark=None,
            created_at=datetime(2026, 8, 5, 10, 30, 0),
        ),
        assigned=assigned,
    )


def a_post(post_id: int = 4) -> PostView:
    return PostView(
        id=post_id,
        dept_id=108,
        post_code="dev",
        post_name="工程师",
        post_category=None,
        post_sort=1,
        status=Status.NORMAL,
        remark=None,
        created_at=datetime(2026, 8, 5, 10, 30, 0),
        dept_name="研发部",
    )


class FakeUserService:
    def __init__(self) -> None:
        self.filters: list[UserListFilter] = []
        self.selectable_asked: list[tuple[Collection[int] | None, int | None]] = []
        self.dept_asked: list[int] = []
        self.profiles_asked: list[int] = []
        self.details_asked: list[int] = []

    async def list_users(self, criteria: UserListFilter) -> PageResult[UserListItem]:
        self.filters.append(criteria)
        return PageResult(records=[a_user_item()], total=11)

    async def list_selectable(
        self, *, user_ids: Collection[int] | None, dept_id: int | None
    ) -> list[UserListItem]:
        self.selectable_asked.append((user_ids, dept_id))
        return [a_user_item()]

    async def list_by_dept(self, dept_id: int) -> list[UserListItem]:
        self.dept_asked.append(dept_id)
        return [a_user_item()]

    async def get_profile(self, user_id: int) -> UserListItem:
        self.profiles_asked.append(user_id)
        if user_id != TARGET_ID:
            raise UserNotFound(user_id)
        return a_user_item(user_id)

    async def get_detail(self, user_id: int) -> UserDetail:
        self.details_asked.append(user_id)
        if user_id != TARGET_ID:
            raise UserNotFound(user_id)
        return UserDetail(user=a_user_item(user_id), role_ids=[2], post_ids=[4])


class FakeUserAdminService:
    def __init__(self) -> None:
        self.created: list[tuple[str, UserDraft]] = []
        self.updated: list[tuple[int, UserDraft]] = []
        self.deleted: list[tuple[Sequence[int], int]] = []
        self.passwords: list[tuple[int, str]] = []
        self.statuses: list[tuple[int, Status]] = []
        self.assigned: list[tuple[int, Sequence[int]]] = []

    async def create(self, tenant_id: str, draft: UserDraft) -> UserListItem:
        self.created.append((tenant_id, draft))
        return a_user_item()

    async def update(self, user_id: int, draft: UserDraft) -> UserListItem:
        self.updated.append((user_id, draft))
        return a_user_item(user_id)

    async def delete(self, user_ids: Sequence[int], *, operator_id: int) -> None:
        self.deleted.append((user_ids, operator_id))

    async def reset_password(self, user_id: int, password: str) -> None:
        self.passwords.append((user_id, password))

    async def change_status(self, user_id: int, status: Status) -> None:
        self.statuses.append((user_id, status))

    async def assign_roles(self, user_id: int, role_ids: Sequence[int]) -> None:
        self.assigned.append((user_id, role_ids))


class FakeRoleService:
    def __init__(self) -> None:
        self.assignable_asked: list[tuple[int | None, bool]] = []

    async def assignable_to(
        self, user_id: int | None, *, only_enabled: bool
    ) -> list[AssignableRole]:
        self.assignable_asked.append((user_id, only_enabled))
        return [a_role(assigned=user_id is not None)]

    async def keys_of_user(self, user_id: int) -> list[str]:
        return ["ops"]


class FakePostService:
    def __init__(self) -> None:
        self.options_asked: list[tuple[int | None, Sequence[int]]] = []

    async def options(self, *, dept_id: int | None, post_ids: Sequence[int]) -> list[PostView]:
        self.options_asked.append((dept_id, post_ids))
        return [a_post()]


class FakeDeptService:
    def __init__(self) -> None:
        self.criteria: list[DeptCriteria] = []

    async def tree(self, criteria: DeptCriteria) -> list[DeptTreeNode]:
        self.criteria.append(criteria)
        return [DeptTreeNode(id=100, parent_id=0, label="研发部", weight=1, disabled=False)]


class FakeMenuService:
    def __init__(self) -> None:
        self.asked: list[tuple[int, bool]] = []

    async def perms_of(self, user_id: int, *, unrestricted: bool) -> list[str]:
        self.asked.append((user_id, unrestricted))
        return ["*:*:*"] if unrestricted else ["system:user:list"]


class Session:
    """`SuperAdminDep` 换成它，端点只用得到这两个字段。"""

    user_id = ADMIN_ID
    tenant_id = "000000"


@pytest.fixture
def users() -> Iterator[FakeUserService]:
    service = FakeUserService()
    app.dependency_overrides[get_user_service] = lambda: service
    app.dependency_overrides[get_super_admin] = Session

    yield service

    app.dependency_overrides.pop(get_user_service, None)
    app.dependency_overrides.pop(get_super_admin, None)


@pytest.fixture
def admin() -> Iterator[FakeUserAdminService]:
    service = FakeUserAdminService()
    app.dependency_overrides[get_user_admin_service] = lambda: service
    app.dependency_overrides[get_super_admin] = Session

    yield service

    app.dependency_overrides.pop(get_user_admin_service, None)
    app.dependency_overrides.pop(get_super_admin, None)


@pytest.fixture
def roles() -> Iterator[FakeRoleService]:
    service = FakeRoleService()
    app.dependency_overrides[get_role_service] = lambda: service

    yield service

    app.dependency_overrides.pop(get_role_service, None)


@pytest.fixture
def posts() -> Iterator[FakePostService]:
    service = FakePostService()
    app.dependency_overrides[get_post_service] = lambda: service

    yield service

    app.dependency_overrides.pop(get_post_service, None)


def test_the_list_uses_ruoyi_filters_and_returns_the_shared_page_shape(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    response = client.get(
        f"{v1_prefix}/system/user/list",
        params={
            "pageNum": 2,
            "pageSize": 5,
            "userName": "ali",
            "nickName": "爱",
            "status": "0",
            "phonenumber": "138",
            "deptId": 100,
            "userIds": "1,2,3",
            "excludeUserIds": "2",
            "params[beginTime]": "2026-08-01T00:00:00Z",
            "params[endTime]": "2026-08-31T23:59:59Z",
            "orderByColumn": "userName,createTime",
            "isAsc": "asc,descending",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == "0000"
    assert body["data"]["total"] == 11
    assert (body["data"]["current"], body["data"]["size"]) == (2, 5)
    assert body["data"]["records"][0] == {
        "userId": 3,
        "tenantId": "000000",
        "deptId": 108,
        "userName": "alice",
        "nickName": "爱丽丝",
        "userType": "sys_user",
        "email": "",
        "phonenumber": "",
        "sex": "1",
        "avatar": None,
        "status": "0",
        "loginIp": "10.0.0.1",
        "loginDate": "2026-08-05 08:00:00",
        "remark": None,
        "createTime": "2026-08-01 08:00:00",
        "deptName": "研发部",
        "postIds": None,
        "roleId": None,
        "roleIds": None,
        "roles": None,
    }
    criteria = users.filters[0]
    assert (criteria.page.current, criteria.page.size) == (2, 5)
    assert criteria.user_ids == (1, 2, 3)
    assert criteria.exclude_user_ids == (2,)
    assert criteria.dept_id == 100
    assert criteria.created_from == datetime(2026, 8, 1)
    assert [(item.field, item.direction) for item in criteria.sort] == [
        ("userName", "asc"),
        ("createTime", "desc"),
    ]


def test_the_list_serializes_unsafe_java_longs_as_strings() -> None:
    response = UserResponse.from_item(
        replace(a_user_item(), id=9_007_199_254_740_991, avatar=9_007_199_254_740_993)
    )

    assert response.user_id == "9007199254740991"
    assert response.avatar == "9007199254740993"


def test_the_list_rejects_an_invalid_id_list(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    response = client.get(f"{v1_prefix}/system/user/list", params={"userIds": "1,nope"})

    assert response.status_code == 422
    assert users.filters == []


def test_the_list_query_rejects_a_reversed_time_range() -> None:
    with pytest.raises(ValueError, match="开始时间不能晚于结束时间"):
        UserListQuery(
            beginTime=datetime(2026, 8, 2, tzinfo=UTC),
            endTime=datetime(2026, 8, 1, tzinfo=UTC),
        )


def test_the_list_rejects_a_sort_field_outside_its_whitelist() -> None:
    with pytest.raises(ValueError, match="不支持按 password 排序"):
        UserListQuery(orderByColumn="password", isAsc="asc")


def test_get_info_returns_the_caller_with_permissions_and_role_keys(
    client: TestClient, v1_prefix: str, users: FakeUserService, roles: FakeRoleService
) -> None:
    menus = FakeMenuService()
    app.dependency_overrides[get_menu_service] = lambda: menus
    app.dependency_overrides[get_info_caller] = lambda: InfoCaller(
        user_id=TARGET_ID, is_super_admin=False
    )

    try:
        response = client.get(f"{v1_prefix}/system/user/getInfo")
    finally:
        app.dependency_overrides.pop(get_menu_service, None)
        app.dependency_overrides.pop(get_info_caller, None)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["permissions"] == ["system:user:list"]
    assert data["roles"] == ["ops"]
    assert data["user"]["userName"] == "alice"
    assert menus.asked == [(TARGET_ID, False)]


def test_get_info_gives_the_super_admin_the_wildcard_permission(
    client: TestClient, v1_prefix: str, users: FakeUserService, roles: FakeRoleService
) -> None:
    menus = FakeMenuService()
    app.dependency_overrides[get_menu_service] = lambda: menus
    app.dependency_overrides[get_info_caller] = lambda: InfoCaller(
        user_id=TARGET_ID, is_super_admin=True
    )

    try:
        response = client.get(f"{v1_prefix}/system/user/getInfo")
    finally:
        app.dependency_overrides.pop(get_menu_service, None)
        app.dependency_overrides.pop(get_info_caller, None)

    assert response.json()["data"]["permissions"] == ["*:*:*"]


def test_the_detail_carries_the_bindings_and_both_option_lists(
    client: TestClient,
    v1_prefix: str,
    users: FakeUserService,
    roles: FakeRoleService,
    posts: FakePostService,
) -> None:
    response = client.get(f"{v1_prefix}/system/user/{TARGET_ID}")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["user"]["userId"] == TARGET_ID
    assert data["roleIds"] == [2]
    assert data["postIds"] == [4]
    assert data["roles"][0]["roleId"] == 2
    assert data["roles"][0]["flag"] is True
    assert data["posts"][0]["postId"] == 4
    # 岗位候选按这个人所在的部门取，不是全租户的岗位
    assert posts.options_asked == [(108, ())]
    # 建号表单的角色候选只回没停用的
    assert roles.assignable_asked == [(TARGET_ID, True)]


def test_the_detail_reports_a_missing_user_as_404_without_logging_the_caller_out(
    client: TestClient,
    v1_prefix: str,
    users: FakeUserService,
    roles: FakeRoleService,
    posts: FakePostService,
) -> None:
    response = client.get(f"{v1_prefix}/system/user/999")

    assert response.status_code == 404
    assert response.json()["code"] == "404"


def test_the_blank_form_only_carries_role_options(
    client: TestClient, v1_prefix: str, users: FakeUserService, roles: FakeRoleService
) -> None:
    response = client.get(f"{v1_prefix}/system/user/")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["user"] is None
    assert (data["roleIds"], data["postIds"], data["posts"]) == (None, None, None)
    assert data["roles"][0]["flag"] is False
    assert roles.assignable_asked == [(None, True)]


def test_option_select_flattens_repeated_and_comma_separated_ids(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    response = client.get(
        f"{v1_prefix}/system/user/optionselect",
        params=[("userIds", "1,2"), ("userIds", "5"), ("deptId", "108")],
    )

    assert response.status_code == 200
    assert users.selectable_asked == [((1, 2, 5), 108)]
    assert response.json()["data"][0]["userName"] == "alice"


def test_option_select_without_ids_asks_for_everything(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    response = client.get(f"{v1_prefix}/system/user/optionselect")

    assert response.status_code == 200
    assert users.selectable_asked == [(None, None)]


def test_the_dept_tree_omits_children_on_leaves(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    depts = FakeDeptService()
    app.dependency_overrides[get_dept_service] = lambda: depts

    try:
        response = client.get(f"{v1_prefix}/system/user/deptTree", params={"deptName": "研发"})
    finally:
        app.dependency_overrides.pop(get_dept_service, None)

    assert response.status_code == 200
    assert response.json()["data"] == [
        {"id": 100, "parentId": 0, "label": "研发部", "weight": 1, "disabled": False}
    ]
    assert depts.criteria == [DeptCriteria(dept_name="研发")]


def test_listing_a_dept_returns_its_members(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    response = client.get(f"{v1_prefix}/system/user/list/dept/108")

    assert response.status_code == 200
    assert users.dept_asked == [108]
    assert response.json()["data"][0]["userId"] == TARGET_ID


def test_the_auth_role_view_includes_disabled_roles_and_marks_the_assigned_ones(
    client: TestClient, v1_prefix: str, users: FakeUserService, roles: FakeRoleService
) -> None:
    response = client.get(f"{v1_prefix}/system/user/authRole/{TARGET_ID}")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["user"]["userId"] == TARGET_ID
    assert data["roles"][0]["flag"] is True
    # 岗位那三个字段不在这个界面里
    assert (data["roleIds"], data["postIds"], data["posts"]) == (None, None, None)
    assert roles.assignable_asked == [(TARGET_ID, False)]


def test_granting_roles_replaces_the_whole_selection(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/user/authRole",
        params=[("userId", TARGET_ID), ("roleIds", "2,3"), ("roleIds", "5")],
    )

    assert response.status_code == 200
    assert admin.assigned == [(TARGET_ID, (2, 3, 5))]


def test_granting_no_role_strips_every_binding(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    response = client.put(f"{v1_prefix}/system/user/authRole", params={"userId": TARGET_ID})

    assert response.status_code == 200
    assert admin.assigned == [(TARGET_ID, ())]


def test_creating_a_user_maps_the_ruoyi_body_onto_the_draft(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/user",
        json={
            "userName": "bob",
            "nickName": "鲍勃",
            "password": "s3cret",
            "deptId": 108,
            "email": "bob@example.com",
            "phonenumber": "13800000000",
            "sex": "0",
            "status": "0",
            "remark": "新人",
            "roleIds": [2],
            "postIds": [4],
        },
    )

    assert response.status_code == 201
    tenant_id, draft = admin.created[0]
    assert tenant_id == "000000"
    assert draft == UserDraft(
        username="bob",
        nickname="鲍勃",
        password="s3cret",
        dept_id=108,
        email="bob@example.com",
        phone="13800000000",
        sex=Sex.MALE,
        status=Status.NORMAL,
        remark="新人",
        role_ids=(2,),
        post_ids=(4,),
    )


def test_creating_a_user_rejects_a_malformed_phone_number(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/user",
        json={"userName": "bob", "nickName": "鲍勃", "phonenumber": "12345"},
    )

    assert response.status_code == 422
    assert admin.created == []


def test_updating_a_user_takes_the_id_from_the_body(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/user",
        json={"userId": TARGET_ID, "userName": "alice", "nickName": "爱丽丝", "roleIds": [2]},
    )

    assert response.status_code == 200
    user_id, draft = admin.updated[0]
    assert (user_id, draft.username, draft.role_ids) == (TARGET_ID, "alice", (2,))
    assert response.json()["msg"] == "修改成功"


def test_deleting_users_passes_the_operator_so_the_use_case_can_refuse_self_deletion(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    response = client.delete(f"{v1_prefix}/system/user/3,4")

    assert response.status_code == 200
    assert admin.deleted == [([3, 4], ADMIN_ID)]


def test_deleting_rejects_a_malformed_id_list(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    response = client.delete(f"{v1_prefix}/system/user/3,nope")

    assert response.status_code == 422
    assert admin.deleted == []


def test_resetting_a_password_keeps_the_plaintext_out_of_the_response(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/user/resetPwd", json={"userId": TARGET_ID, "password": "n3wpass"}
    )

    assert response.status_code == 200
    assert admin.passwords == [(TARGET_ID, "n3wpass")]
    assert response.json()["data"] is None


def test_resetting_a_password_rejects_a_short_one(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/user/resetPwd", json={"userId": TARGET_ID, "password": "abc"}
    )

    assert response.status_code == 422
    assert admin.passwords == []


def test_changing_the_status_only_carries_the_two_fields(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/user/changeStatus", json={"userId": TARGET_ID, "status": "1"}
    )

    assert response.status_code == 200
    assert admin.statuses == [(TARGET_ID, Status.DISABLED)]


def test_granting_with_an_empty_parameter_strips_every_binding(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    """前端把穿梭框清空后发的是 `roleIds=`，当成 422 的话"摘掉全部角色"就做不了了。"""
    response = client.put(
        f"{v1_prefix}/system/user/authRole", params={"userId": TARGET_ID, "roleIds": ""}
    )

    assert response.status_code == 200
    assert admin.assigned == [(TARGET_ID, ())]
