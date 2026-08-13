"""个人中心接口：入参怎么解析、响应长什么样。用例本身在 test_profile_service.py 里。

字段名和路径是和前端的契约，这个文件盯的就是它们别被改掉。

**这几条都不覆盖 `get_super_admin`**：个人中心该对每个登录用户开放，挂了超管门禁的话这些
用例会当场红。
"""

from __future__ import annotations

from collections.abc import Collection, Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.auth.dependencies import get_current_session
from app.modules.post.api.deps import get_post_service
from app.modules.post.service import PostView
from app.modules.role.api.deps import get_role_service
from app.modules.role.constants import DataScope
from app.modules.role.service import RoleView
from app.modules.user.api.deps import get_user_profile_service
from app.modules.user.constants import Sex
from app.modules.user.dependencies import get_user_service
from app.modules.user.exceptions import (
    AvatarTypeRejected,
    OldPasswordMismatch,
    PasswordUnchanged,
)
from app.modules.user.listing import UserListItem
from app.modules.user.ports import AvatarUpload, StoredAvatar
from app.modules.user.service import ProfileDraft, UserBindings
from app.shared.enums import Status
from tests.conftest import grant

# 会话里的那个人。不是 1 号：个人中心不该只有超管进得来。
SELF_ID = 7


def a_user_item(**overrides: object) -> UserListItem:
    fields: dict[str, object] = {
        "id": SELF_ID,
        "tenant_id": "000000",
        "dept_id": 108,
        "username": "alice",
        "nickname": "爱丽丝",
        "user_type": "sys_user",
        "email": "a@b.com",
        "phone": "13800000001",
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


def a_role(role_id: int, role_name: str) -> RoleView:
    return RoleView(
        id=role_id,
        role_name=role_name,
        role_key=f"key-{role_id}",
        role_sort=role_id,
        data_scope=DataScope.ALL,
        menu_check_strictly=True,
        dept_check_strictly=True,
        status=Status.NORMAL,
        remark=None,
        created_at=datetime(2026, 8, 5, 10, 30, 0),
    )


def a_post(post_id: int, post_name: str) -> PostView:
    return PostView(
        id=post_id,
        dept_id=108,
        post_code=f"code-{post_id}",
        post_name=post_name,
        post_category=None,
        post_sort=post_id,
        status=Status.NORMAL,
        remark=None,
        created_at=datetime(2026, 8, 5, 10, 30, 0),
        dept_name="研发部",
    )


class FakeUserService:
    def __init__(self) -> None:
        self.profiles_asked: list[int] = []

    async def get_profile(self, user_id: int) -> UserListItem:
        self.profiles_asked.append(user_id)
        return a_user_item()

    async def bindings_of(self, user_ids: Collection[int]) -> dict[int, UserBindings]:
        return {user_id: UserBindings(role_ids=[2, 3], post_ids=[4]) for user_id in user_ids}


class FakeProfileService:
    def __init__(self) -> None:
        self.updated: list[tuple[int, ProfileDraft]] = []
        self.passwords: list[tuple[int, str, str]] = []
        self.avatars: list[tuple[int, AvatarUpload]] = []
        self.refusal: Exception | None = None

    async def update(self, user_id: int, draft: ProfileDraft) -> UserListItem:
        self.updated.append((user_id, draft))
        return a_user_item(nickname=draft.nickname, email=draft.email, phone=draft.phone)

    async def change_password(self, user_id: int, *, old_password: str, new_password: str) -> None:
        self.passwords.append((user_id, old_password, new_password))
        if self.refusal is not None:
            raise self.refusal

    async def change_avatar(self, user_id: int, upload: AvatarUpload) -> StoredAvatar:
        self.avatars.append((user_id, upload))
        if self.refusal is not None:
            raise self.refusal
        return StoredAvatar(id=901, url="https://cdn.test/901.png")


class FakeRoleService:
    async def views_of(self, role_ids: Collection[int]) -> list[RoleView]:
        names = {2: "运维", 3: "财务"}
        return [a_role(role_id, names[role_id]) for role_id in sorted(role_ids)]


class FakePostService:
    async def views_of(self, post_ids: Collection[int]) -> list[PostView]:
        return [a_post(post_id, "工程师") for post_id in sorted(post_ids)]


@pytest.fixture
def users() -> Iterator[FakeUserService]:
    service = FakeUserService()
    grant(user_id=SELF_ID)
    app.dependency_overrides[get_user_service] = lambda: service
    app.dependency_overrides[get_role_service] = FakeRoleService
    app.dependency_overrides[get_post_service] = FakePostService

    yield service

    app.dependency_overrides.pop(get_current_session, None)
    app.dependency_overrides.pop(get_user_service, None)
    app.dependency_overrides.pop(get_role_service, None)
    app.dependency_overrides.pop(get_post_service, None)


@pytest.fixture
def profiles(users: FakeUserService) -> Iterator[FakeProfileService]:
    service = FakeProfileService()
    app.dependency_overrides[get_user_profile_service] = lambda: service

    yield service

    app.dependency_overrides.pop(get_user_profile_service, None)


def test_the_profile_returns_the_user_plus_the_two_comma_joined_groups(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    response = client.get(f"{v1_prefix}/system/user/profile")

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == "0000"
    assert body["data"]["roleGroup"] == "运维,财务"
    assert body["data"]["postGroup"] == "工程师"
    assert body["data"]["user"]["userId"] == SELF_ID
    assert body["data"]["user"]["nickName"] == "爱丽丝"
    assert body["data"]["user"]["roleIds"] == [2, 3]


def test_the_profile_is_the_caller_from_the_session(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    """id 不从路径也不从查询参数来，否则这条接口就成了"看任何人的资料"。"""
    client.get(f"{v1_prefix}/system/user/profile", params={"userId": 1})

    assert users.profiles_asked == [SELF_ID]


def test_an_anonymous_request_is_rejected(client: TestClient, v1_prefix: str) -> None:
    response = client.get(f"{v1_prefix}/system/user/profile")

    assert response.status_code == 401


def test_updating_the_profile_reads_the_ruoyi_field_names(
    client: TestClient, v1_prefix: str, profiles: FakeProfileService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/user/profile",
        json={
            "nickName": "新昵称",
            "email": "new@b.com",
            "phonenumber": "13900000002",
            "sex": "0",
        },
    )

    assert response.status_code == 200
    assert response.json()["data"]["user"]["nickName"] == "新昵称"
    assert profiles.updated == [
        (
            SELF_ID,
            ProfileDraft(nickname="新昵称", email="new@b.com", phone="13900000002", sex=Sex.MALE),
        )
    ]


def test_updating_the_profile_ignores_a_user_id_in_the_body(
    client: TestClient, v1_prefix: str, profiles: FakeProfileService
) -> None:
    """请求体里没有这个字段，传了也只能改到自己那一行。"""
    client.put(
        f"{v1_prefix}/system/user/profile",
        json={"nickName": "新昵称", "userId": 1, "userName": "root", "status": "1"},
    )

    user_id, draft = profiles.updated[0]
    assert user_id == SELF_ID
    assert draft == ProfileDraft(nickname="新昵称")


def test_clearing_the_email_and_phone_is_not_a_validation_error(
    client: TestClient, v1_prefix: str, profiles: FakeProfileService
) -> None:
    """表单清空后前端回传的是空串，那是"不填"，不是一个格式不对的邮箱。"""
    response = client.put(
        f"{v1_prefix}/system/user/profile",
        json={"nickName": "新昵称", "email": "", "phonenumber": ""},
    )

    assert response.status_code == 200
    assert profiles.updated[0][1] == ProfileDraft(nickname="新昵称", email=None, phone=None)


def test_the_email_is_normalized_before_it_reaches_the_use_case(
    client: TestClient, v1_prefix: str, profiles: FakeProfileService
) -> None:
    """落库的必须是规范化之后的值，否则这个人下次按小写登录就查不到自己。"""
    response = client.put(
        f"{v1_prefix}/system/user/profile",
        json={"nickName": "新昵称", "email": "  New@Example.COM  "},
    )

    assert response.status_code == 200
    assert profiles.updated[0][1].email == "new@example.com"


def test_a_malformed_email_is_still_rejected(
    client: TestClient, v1_prefix: str, profiles: FakeProfileService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/user/profile", json={"nickName": "新昵称", "email": "not-an-email"}
    )

    assert response.status_code == 422
    assert profiles.updated == []


def test_changing_the_password_passes_both_secrets_to_the_use_case(
    client: TestClient, v1_prefix: str, profiles: FakeProfileService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/user/profile/updatePwd",
        json={"oldPassword": "old-s3cret", "newPassword": "new-s3cret"},
    )

    assert response.status_code == 200
    assert response.json()["code"] == "0000"
    assert profiles.passwords == [(SELF_ID, "old-s3cret", "new-s3cret")]


def test_a_wrong_old_password_comes_back_as_a_bad_request(
    client: TestClient, v1_prefix: str, profiles: FakeProfileService
) -> None:
    """400 而不是 401：他的令牌是好的，被 401 弹回登录页的话密码就永远改不成了。"""
    profiles.refusal = OldPasswordMismatch(SELF_ID)

    response = client.put(
        f"{v1_prefix}/system/user/profile/updatePwd",
        json={"oldPassword": "not-it", "newPassword": "new-s3cret"},
    )

    assert response.status_code == 400
    assert response.json()["msg"] == "旧密码不正确"


def test_reusing_the_current_password_comes_back_as_a_bad_request(
    client: TestClient, v1_prefix: str, profiles: FakeProfileService
) -> None:
    profiles.refusal = PasswordUnchanged(SELF_ID)

    response = client.put(
        f"{v1_prefix}/system/user/profile/updatePwd",
        json={"oldPassword": "old-s3cret", "newPassword": "old-s3cret"},
    )

    assert response.status_code == 400
    assert response.json()["msg"] == "新密码不能与旧密码相同"


def test_a_short_new_password_is_rejected_before_the_use_case(
    client: TestClient, v1_prefix: str, profiles: FakeProfileService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/user/profile/updatePwd",
        json={"oldPassword": "old-s3cret", "newPassword": "abc"},
    )

    assert response.status_code == 422
    assert profiles.passwords == []


def test_a_short_old_password_still_gets_through(
    client: TestClient, v1_prefix: str, profiles: FakeProfileService
) -> None:
    """从 RuoYi 导过来的账号可能是在更松的规则下设的密码，按新下限卡会让他改不了密码。"""
    response = client.put(
        f"{v1_prefix}/system/user/profile/updatePwd",
        json={"oldPassword": "abc", "newPassword": "new-s3cret"},
    )

    assert response.status_code == 200
    assert profiles.passwords == [(SELF_ID, "abc", "new-s3cret")]


def test_the_avatar_is_read_from_the_ruoyi_form_field(
    client: TestClient, v1_prefix: str, profiles: FakeProfileService
) -> None:
    """字段名是和前端的契约，改了这条请求就一律 422。"""
    response = client.post(
        f"{v1_prefix}/system/user/profile/avatar",
        files={"avatarfile": ("me.png", b"png-bytes", "image/png")},
    )

    assert response.status_code == 200
    assert response.json()["data"]["imgUrl"] == "https://cdn.test/901.png"
    user_id, upload = profiles.avatars[0]
    assert user_id == SELF_ID
    assert (upload.original_name, upload.content_type) == ("me.png", "image/png")


def test_an_avatar_under_another_field_name_is_a_validation_error(
    client: TestClient, v1_prefix: str, profiles: FakeProfileService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/user/profile/avatar",
        files={"file": ("me.png", b"png-bytes", "image/png")},
    )

    assert response.status_code == 422
    assert profiles.avatars == []


def test_a_rejected_avatar_format_comes_back_as_a_bad_request(
    client: TestClient, v1_prefix: str, profiles: FakeProfileService
) -> None:
    profiles.refusal = AvatarTypeRejected("me.svg")

    response = client.post(
        f"{v1_prefix}/system/user/profile/avatar",
        files={"avatarfile": ("me.svg", b"<svg/>", "image/svg+xml")},
    )

    assert response.status_code == 400
    assert response.json()["msg"] == "头像只支持 bmp、gif、jpg、jpeg、png 格式"


def test_the_avatar_belongs_to_the_caller_from_the_session(
    client: TestClient, v1_prefix: str, profiles: FakeProfileService
) -> None:
    """请求体里带 userId 也换不了别人的头像。"""
    client.post(
        f"{v1_prefix}/system/user/profile/avatar",
        files={"avatarfile": ("me.png", b"png-bytes", "image/png")},
        data={"userId": "1"},
    )

    assert [user_id for user_id, _ in profiles.avatars] == [SELF_ID]


def test_the_caller_sees_their_own_phone_and_email_in_full(
    client: TestClient, v1_prefix: str, users: FakeUserService
) -> None:
    """这两个字段按 system:user:edit 脱敏，而这里回的是本人那一行，脱敏防的不是这个。

    靠路由上的 `allow_self_view()`，不是靠给个人中心另建一份不带注解的响应体。摘掉它这条
    就会红：拿到的是掩码，而这个人正在看自己的资料。
    """
    grant("system:user:list", roles=["common"], user_id=SELF_ID)

    response = client.get(f"{v1_prefix}/system/user/profile")

    user = response.json()["data"]["user"]
    assert user["phonenumber"] == "13800000001"
    assert user["email"] == "a@b.com"
