"""个人中心的两个用例，连内存 sqlite。

改资料和改密码都断言数据真的落库了：会话依赖不替谁提交，用例忘了 commit 的话数据会被静默
丢掉，只看返回值发现不了。
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password, verify_password
from app.modules.user.constants import SUPER_ADMIN_ID, Sex
from app.modules.user.exceptions import (
    EmailTaken,
    OldPasswordMismatch,
    PasswordUnchanged,
    PhoneTaken,
    SessionUserGone,
)
from app.modules.user.models import User
from app.modules.user.repository import UserRepository
from app.modules.user.service import ProfileDraft, UserProfileService
from app.shared.enums import Status

from .conftest import make_user

OLD_PASSWORD = "old-s3cret"
NEW_PASSWORD = "new-s3cret"


async def a_user(session: AsyncSession, **overrides: object) -> User:
    user = make_user(**overrides)
    session.add(user)
    await session.commit()
    return user


async def test_updating_the_profile_writes_the_four_editable_fields(
    profile_service: UserProfileService, async_session: AsyncSession
) -> None:
    user = await a_user(async_session, nickname="老昵称")

    item = await profile_service.update(
        user.id,
        ProfileDraft(nickname="新昵称", email="a@b.com", phone="13800000001", sex=Sex.FEMALE),
    )

    assert (item.nickname, item.email, item.phone, item.sex) == (
        "新昵称",
        "a@b.com",
        "13800000001",
        Sex.FEMALE,
    )
    reloaded = await UserRepository(async_session).find_by_id(user.id)
    assert reloaded is not None
    assert (reloaded.nickname, reloaded.email, reloaded.phonenumber) == (
        "新昵称",
        "a@b.com",
        "13800000001",
    )


async def test_updating_the_profile_leaves_the_admin_only_columns_alone(
    profile_service: UserProfileService, async_session: AsyncSession
) -> None:
    """账号名、状态、部门只有管理端能改，个人中心那条路碰不到它们。"""
    user = await a_user(async_session, username="alice", status=Status.DISABLED, dept_id=108)

    await profile_service.update(user.id, ProfileDraft(nickname="新昵称"))

    reloaded = await UserRepository(async_session).find_by_id(user.id)
    assert reloaded is not None
    assert (reloaded.username, reloaded.status, reloaded.dept_id) == (
        "alice",
        Status.DISABLED,
        108,
    )


async def test_the_super_admin_can_edit_their_own_profile(
    profile_service: UserProfileService, async_session: AsyncSession
) -> None:
    """管理端的写用例一律拦超管，这条路不该跟着拦——挡住的话 1 号账号连昵称都改不了。"""
    admin = await a_user(async_session, username="admin", id=SUPER_ADMIN_ID)

    item = await profile_service.update(admin.id, ProfileDraft(nickname="超级管理员"))

    assert item.nickname == "超级管理员"


async def test_a_phone_taken_by_someone_else_is_rejected(
    profile_service: UserProfileService, async_session: AsyncSession
) -> None:
    await a_user(async_session, username="bob", phonenumber="13800000001")
    user = await a_user(async_session, username="alice")

    with pytest.raises(PhoneTaken):
        await profile_service.update(user.id, ProfileDraft(nickname="爱丽丝", phone="13800000001"))


async def test_an_email_taken_by_someone_else_is_rejected(
    profile_service: UserProfileService, async_session: AsyncSession
) -> None:
    await a_user(async_session, username="bob", email="taken@b.com")
    user = await a_user(async_session, username="alice")

    with pytest.raises(EmailTaken):
        await profile_service.update(user.id, ProfileDraft(nickname="爱丽丝", email="taken@b.com"))


async def test_keeping_your_own_phone_and_email_is_not_a_conflict(
    profile_service: UserProfileService, async_session: AsyncSession
) -> None:
    """只改昵称时那两项原样回传，查重查的是"被谁占着"，占着的是他自己。"""
    user = await a_user(async_session, username="alice", phonenumber="13800000001", email="a@b.com")

    item = await profile_service.update(
        user.id, ProfileDraft(nickname="新昵称", phone="13800000001", email="a@b.com")
    )

    assert item.nickname == "新昵称"


async def test_updating_the_profile_of_a_deleted_account_asks_for_a_new_login(
    profile_service: UserProfileService, async_session: AsyncSession
) -> None:
    """找不到的是发请求的人自己，该被登出，不是回一条 404。"""
    with pytest.raises(SessionUserGone):
        await profile_service.update(4040, ProfileDraft(nickname="谁"))


async def test_changing_the_password_stores_a_hash_of_the_new_one(
    profile_service: UserProfileService, async_session: AsyncSession
) -> None:
    user = await a_user(async_session, password=hash_password(OLD_PASSWORD))

    await profile_service.change_password(
        user.id, old_password=OLD_PASSWORD, new_password=NEW_PASSWORD
    )

    reloaded = await UserRepository(async_session).find_by_id(user.id)
    assert reloaded is not None
    assert verify_password(NEW_PASSWORD, reloaded.password)
    assert not verify_password(OLD_PASSWORD, reloaded.password)


async def test_a_wrong_old_password_leaves_the_stored_one_untouched(
    profile_service: UserProfileService, async_session: AsyncSession
) -> None:
    user = await a_user(async_session, password=hash_password(OLD_PASSWORD))

    with pytest.raises(OldPasswordMismatch):
        await profile_service.change_password(
            user.id, old_password="not-it", new_password=NEW_PASSWORD
        )

    reloaded = await UserRepository(async_session).find_by_id(user.id)
    assert reloaded is not None
    assert verify_password(OLD_PASSWORD, reloaded.password)


async def test_the_new_password_cannot_be_the_current_one(
    profile_service: UserProfileService, async_session: AsyncSession
) -> None:
    user = await a_user(async_session, password=hash_password(OLD_PASSWORD))

    with pytest.raises(PasswordUnchanged):
        await profile_service.change_password(
            user.id, old_password=OLD_PASSWORD, new_password=OLD_PASSWORD
        )


async def test_an_account_that_never_had_a_password_cannot_claim_it_with_a_blank_one(
    profile_service: UserProfileService, async_session: AsyncSession
) -> None:
    """password 列存的是空串那个哨兵值。放行的话谁先打过来谁就把这个账号占了。"""
    user = await a_user(async_session, password="")

    with pytest.raises(OldPasswordMismatch):
        await profile_service.change_password(user.id, old_password="", new_password=NEW_PASSWORD)
