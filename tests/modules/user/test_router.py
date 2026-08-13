"""用户管理接口：入参怎么解析、响应长什么样。用例本身在 test_service.py 里。

字段名和路径是和前端的契约，这个文件盯的就是它们别被改掉。
"""

from collections.abc import Collection, Iterator, Sequence
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.core.pagination import PageResult, PageWindow
from app.main import app
from app.modules.auth.dependencies import get_current_session
from app.modules.menu.dependencies import get_menu_service
from app.modules.oss.dependencies import get_oss_service
from app.modules.post.api.deps import get_post_service
from app.modules.post.service import PostView
from app.modules.role.api.deps import get_role_service
from app.modules.role.constants import DataScope
from app.modules.role.service import AssignableRole, RoleView
from app.modules.user.api.binding import UserBinding
from app.modules.user.api.deps import get_user_admin_service
from app.modules.user.api.v1.schemas import UserListQuery, UserResponse
from app.modules.user.constants import Sex, UserPerm
from app.modules.user.dependencies import get_user_service
from app.modules.user.exceptions import UserNotFound
from app.modules.user.listing import UserListFilter, UserListItem
from app.modules.user.service import UserBindings, UserDetail, UserDraft
from app.shared.enums import Status
from tests.conftest import grant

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


def role_payload(role_id: int = 2) -> dict[str, object]:
    """`a_role` 在响应里长的样子。`flag` 为真：`user.roles` 里的都是他挂着的。"""
    return {
        "roleId": role_id,
        "roleName": "运维",
        "roleKey": "ops",
        "roleSort": 3,
        "dataScope": "1",
        "menuCheckStrictly": True,
        "deptCheckStrictly": True,
        "status": "0",
        "remark": None,
        "createTime": "2026-08-05 10:30:00",
        "flag": True,
        "superAdmin": False,
    }


def post_payload(post_id: int = 4) -> dict[str, object]:
    """`a_post` 在响应里长的样子。"""
    return {
        "postId": post_id,
        "deptId": 108,
        "postCode": "dev",
        "postName": "工程师",
        "postCategory": None,
        "postSort": 1,
        "status": "0",
        "remark": None,
        "createTime": "2026-08-05 10:30:00",
        "deptName": "研发部",
    }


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
        self.windows: list[PageWindow] = []
        self.selectable_asked: list[tuple[Collection[int] | None, int | None]] = []
        self.dept_asked: list[int] = []
        self.profiles_asked: list[int] = []
        self.details_asked: list[int] = []
        self.bindings_asked: list[list[int]] = []
        # 列表回的那一行。要验字段怎么序列化的用例自己换掉它。
        self.item = a_user_item()

    async def list_users(
        self, criteria: UserListFilter, window: PageWindow
    ) -> PageResult[UserListItem]:
        self.filters.append(criteria)
        self.windows.append(window)
        return PageResult(records=[self.item], total=11)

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

    async def get_managed_profile(self, user_id: int) -> UserListItem:
        return await self.get_profile(user_id)

    async def get_detail(self, user_id: int) -> UserDetail:
        self.details_asked.append(user_id)
        if user_id != TARGET_ID:
            raise UserNotFound(user_id)
        return UserDetail(user=a_user_item(user_id), role_ids=[2], post_ids=[4])

    async def bindings_of(self, user_ids: Collection[int]) -> dict[int, UserBindings]:
        self.bindings_asked.append(list(user_ids))
        return {user_id: UserBindings(role_ids=[2], post_ids=[4]) for user_id in user_ids}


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
        self.views_asked: list[list[int]] = []

    async def assignable_to(
        self, user_id: int | None, *, only_enabled: bool
    ) -> list[AssignableRole]:
        self.assignable_asked.append((user_id, only_enabled))
        return [a_role(assigned=user_id is not None)]

    async def keys_of_user(self, user_id: int) -> list[str]:
        return ["ops"]

    async def views_of(self, role_ids: Collection[int]) -> list[RoleView]:
        self.views_asked.append(sorted(role_ids))
        return [a_role(role_id).role for role_id in sorted(role_ids)]


class FakePostService:
    def __init__(self) -> None:
        self.options_asked: list[tuple[int | None, Sequence[int]]] = []
        self.views_asked: list[list[int]] = []

    async def options(self, *, dept_id: int | None, post_ids: Sequence[int]) -> list[PostView]:
        self.options_asked.append((dept_id, post_ids))
        return [a_post()]

    async def views_of(self, post_ids: Collection[int]) -> list[PostView]:
        self.views_asked.append(sorted(post_ids))
        return [a_post(post_id) for post_id in sorted(post_ids)]


class FakeOssService:
    """文件库的替身。把头像 id 换成地址只用得到这一个方法。"""

    def __init__(self) -> None:
        self.asked: list[list[int]] = []

    async def urls_of(self, oss_ids: Collection[int]) -> dict[int, str]:
        self.asked.append(sorted(oss_ids))
        return {oss_id: f"https://cdn.test/{oss_id}.png" for oss_id in oss_ids}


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
    grant()

    yield service

    app.dependency_overrides.pop(get_user_service, None)
    app.dependency_overrides.pop(get_current_session, None)


@pytest.fixture
def admin() -> Iterator[FakeUserAdminService]:
    service = FakeUserAdminService()
    app.dependency_overrides[get_user_admin_service] = lambda: service
    grant()

    yield service

    app.dependency_overrides.pop(get_user_admin_service, None)
    app.dependency_overrides.pop(get_current_session, None)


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


@pytest.fixture
def files() -> Iterator[FakeOssService]:
    service = FakeOssService()
    app.dependency_overrides[get_oss_service] = lambda: service

    yield service

    app.dependency_overrides.pop(get_oss_service, None)


def test_the_list_uses_ruoyi_filters_and_returns_the_shared_page_shape(
    client: TestClient,
    v1_prefix: str,
    users: FakeUserService,
    roles: FakeRoleService,
    posts: FakePostService,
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
        "postIds": [4],
        "roleIds": [2],
        "roles": [role_payload()],
        "posts": [post_payload()],
    }
    criteria = users.filters[0]
    assert users.windows[0] == PageWindow(current=2, size=5)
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
        replace(a_user_item(), id=9_007_199_254_740_991),
        UserBinding(role_ids=[9_007_199_254_740_993], post_ids=[4]),
    )

    assert response.user_id == "9007199254740991"
    assert response.role_ids == ["9007199254740993"]


def test_the_list_shows_the_avatar_as_an_address_not_a_file_id(
    client: TestClient,
    v1_prefix: str,
    users: FakeUserService,
    roles: FakeRoleService,
    posts: FakePostService,
    files: FakeOssService,
) -> None:
    """前端拿到就能塞进 img，不用再打一次文件接口。地址一页问一次，不是一行一次。"""
    users.item = replace(a_user_item(), avatar=901)

    response = client.get(f"{v1_prefix}/system/user/list")

    assert response.json()["data"]["records"][0]["avatar"] == "https://cdn.test/901.png"
    assert files.asked == [[901]]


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


def test_get_info_echoes_the_authority_stored_in_the_session(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    grant("system:user:list", roles=["ops"], user_id=TARGET_ID)

    try:
        response = client.get(f"{v1_prefix}/system/user/getInfo")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["permissions"] == ["system:user:list"]
    assert data["roles"] == ["ops"]
    assert data["user"]["userName"] == "alice"


def test_get_info_does_not_recompute_the_authority_from_the_database(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    """回的必须是会话里那一份，不能现查。

    现查回的是此刻的授权，而 require_perm 判的是签发令牌时存下的那份。管理员刚加了权限，
    前端据此把按钮亮出来，一点却是 403 —— 按钮亮着接口不通，最难查的那一类。
    """
    menus = FakeMenuService()
    app.dependency_overrides[get_menu_service] = lambda: menus
    grant("system:user:list", user_id=TARGET_ID)

    try:
        response = client.get(f"{v1_prefix}/system/user/getInfo")
    finally:
        app.dependency_overrides.clear()

    assert response.json()["data"]["permissions"] == ["system:user:list"]
    assert menus.asked == []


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
    # 同一批绑定关系在 user 里也给一份，前端读哪边都行
    assert (data["user"]["roleIds"], data["user"]["postIds"]) == ([2], [4])
    assert [role["roleId"] for role in data["user"]["roles"]] == [2]
    # 岗位候选按这个人所在的部门取，不是全租户的岗位
    assert posts.options_asked == [(108, ())]
    # 建号表单的角色候选只回没停用的
    assert roles.assignable_asked == [(TARGET_ID, True)]


def test_the_list_loads_every_row_bindings_in_one_batch(
    client: TestClient,
    v1_prefix: str,
    users: FakeUserService,
    roles: FakeRoleService,
    posts: FakePostService,
) -> None:
    response = client.get(f"{v1_prefix}/system/user/list")

    assert response.status_code == 200
    # 一页所有人一次问完，不是逐行去查
    assert users.bindings_asked == [[TARGET_ID]]
    assert (roles.views_asked, posts.views_asked) == ([[2]], [[4]])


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
    # 他挂着的那批，顶层和 user 里都给
    assert data["roleIds"] == [2]
    assert data["user"]["roleIds"] == [2]
    assert [role["roleId"] for role in data["user"]["roles"]] == [2]
    # 岗位的候选不在这个界面里，但 user 里那份照常给
    assert (data["postIds"], data["posts"]) == (None, None)
    assert data["user"]["postIds"] == [4]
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


def test_creating_a_user_normalizes_the_email(
    client: TestClient, v1_prefix: str, admin: FakeUserAdminService
) -> None:
    """管理端建号和用户自己登录填的是同一个地址，两条路不归一到同一个值就登不进来。"""
    response = client.post(
        f"{v1_prefix}/system/user",
        json={"userName": "bob", "nickName": "鲍勃", "email": "  Bob@Example.COM  "},
    )

    assert response.status_code == 201
    assert admin.created[0][1].email == "bob@example.com"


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


def test_the_list_masks_the_phone_and_email_without_the_edit_perm(
    client: TestClient,
    v1_prefix: str,
    users: FakeUserService,
    roles: FakeRoleService,
    posts: FakePostService,
) -> None:
    """这两个字段的脱敏在真实的 HTTP 路径上生效，不只是在 model_dump 上。

    判定函数是请求入口放进 ContextVar 的，而序列化发生在端点返回之后。这条钉住的就是那时
    它还在。
    """
    users.item = a_user_item(email="bob@example.com", phone="13800000000")
    grant(UserPerm.LIST)

    body = client.get(f"{v1_prefix}/system/user/list").json()

    assert body["data"]["records"][0]["phonenumber"] == "138****0000"
    assert body["data"]["records"][0]["email"] == "b***@example.com"


def test_the_list_shows_them_in_full_with_the_edit_perm(
    client: TestClient,
    v1_prefix: str,
    users: FakeUserService,
    roles: FakeRoleService,
    posts: FakePostService,
) -> None:
    users.item = a_user_item(email="bob@example.com", phone="13800000000")
    grant(UserPerm.LIST, UserPerm.EDIT)

    body = client.get(f"{v1_prefix}/system/user/list").json()

    assert body["data"]["records"][0]["phonenumber"] == "13800000000"
    assert body["data"]["records"][0]["email"] == "bob@example.com"
