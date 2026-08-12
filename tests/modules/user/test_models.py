import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.infra.db.mixins import DelFlag
from app.modules.user.constants import PHONE_COLUMN_LENGTH, Sex
from app.modules.user.exceptions import UserDisabled
from app.modules.user.models import User
from app.shared.enums import Status

from .conftest import make_user


def test_defaults_land_on_a_freshly_inserted_row(session: Session) -> None:
    session.add(make_user())
    session.commit()

    user = session.scalars(select(User)).one()
    assert user.del_flag == DelFlag.EXISTS
    assert user.status == Status.NORMAL
    assert user.sex == Sex.UNKNOWN
    assert user.password == ""
    assert user.created_at is not None


def test_two_tenants_can_use_the_same_account_name(session: Session) -> None:
    session.add_all([make_user(tenant_id="000000"), make_user(tenant_id="000001")])
    session.commit()

    assert len(session.scalars(select(User)).all()) == 2


def test_one_tenant_cannot_use_an_account_name_twice(session: Session) -> None:
    session.add(make_user(tenant_id="000000"))
    session.commit()

    session.add(make_user(tenant_id="000000"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_the_account_name_is_free_again_after_a_soft_delete(session: Session) -> None:
    """不归档改名的话这里会撞唯一索引，而冲突的那一行业务查询根本看不见。"""
    original = make_user(tenant_id="000000")
    session.add(original)
    session.commit()
    original.mark_deleted()
    session.commit()

    session.add(make_user(tenant_id="000000"))
    session.commit()

    assert sorted(user.username for user in session.scalars(select(User))) == [
        "alice",
        f"alice#{original.id}",
    ]


def test_two_tenants_can_use_the_same_email(session: Session) -> None:
    session.add_all(
        [
            make_user(tenant_id="000000", email="alice@example.com"),
            make_user(tenant_id="000001", email="alice@example.com"),
        ]
    )
    session.commit()

    assert len(session.scalars(select(User)).all()) == 2


def test_one_tenant_cannot_use_an_email_twice(session: Session) -> None:
    """邮箱是一条登录方式，重复了就没法确定验证码放谁进来。"""
    session.add(make_user(username="alice", email="shared@example.com"))
    session.commit()

    session.add(make_user(username="bob", email="shared@example.com"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_any_number_of_accounts_may_leave_the_email_empty(session: Session) -> None:
    """没绑邮箱的存 NULL，多行 NULL 在唯一性上互不冲突——绝大多数账号都在这一档。"""
    session.add_all([make_user(username="alice"), make_user(username="bob")])
    session.commit()

    assert len(session.scalars(select(User)).all()) == 2


def test_the_email_is_free_again_after_a_soft_delete(session: Session) -> None:
    """不归档的话被删账号的邮箱永久占着索引，那个人重新入职就再也建不出来。"""
    original = make_user(username="alice", email="alice@example.com")
    session.add(original)
    session.commit()
    original.mark_deleted()
    session.commit()

    session.add(make_user(username="alice2", email="alice@example.com"))
    session.commit()

    assert sorted(user.email for user in session.scalars(select(User))) == [
        "alice@example.com",
        f"alice@example.com#{original.id}",
    ]


def test_deleting_an_account_without_an_email_leaves_it_null(session: Session) -> None:
    """归档的是"占着位置的值"，NULL 本来就不占位置，给它编一个 `#42` 只是脏数据。"""
    user = make_user()
    session.add(user)
    session.commit()

    user.mark_deleted()
    session.commit()

    assert user.email is None


def test_the_archived_email_stays_within_the_column(session: Session) -> None:
    """截断发生在原值那头，后缀必须完整保留，否则归档值可能重复。"""
    user = make_user(email="a" * 38 + "@example.com")
    session.add(user)
    session.commit()

    user.mark_deleted()

    assert len(user.email or "") == 50
    assert (user.email or "").endswith(f"#{user.id}")


def test_two_tenants_can_use_the_same_phone(session: Session) -> None:
    session.add_all(
        [
            make_user(tenant_id="000000", phonenumber="13800138000"),
            make_user(tenant_id="000001", phonenumber="13800138000"),
        ]
    )
    session.commit()

    assert len(session.scalars(select(User)).all()) == 2


def test_one_tenant_cannot_use_a_phone_twice(session: Session) -> None:
    """手机号也是一条登录方式，重复了就没法确定短信验证码放谁进来。"""
    session.add(make_user(username="alice", phonenumber="13800138000"))
    session.commit()

    session.add(make_user(username="bob", phonenumber="13800138000"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_any_number_of_accounts_may_leave_the_phone_empty(session: Session) -> None:
    """没填号码的存 NULL，多行 NULL 在唯一性上互不冲突。"""
    session.add_all([make_user(username="alice"), make_user(username="bob")])
    session.commit()

    assert len(session.scalars(select(User)).all()) == 2


def test_the_phone_is_free_again_after_a_soft_delete(session: Session) -> None:
    """不归档的话被删账号的号码永久占着索引，那个人重新入职就再也建不出来。"""
    original = make_user(username="alice", phonenumber="13800138000")
    session.add(original)
    session.commit()
    original.mark_deleted()
    session.commit()

    session.add(make_user(username="alice2", phonenumber="13800138000"))
    session.commit()

    assert sorted(user.phonenumber for user in session.scalars(select(User))) == [
        "13800138000",
        f"13800138000#{original.id}",
    ]


def test_deleting_an_account_without_a_phone_leaves_it_null(session: Session) -> None:
    user = make_user()
    session.add(user)
    session.commit()

    user.mark_deleted()
    session.commit()

    assert user.phonenumber is None


def test_the_archived_phone_keeps_the_whole_number(session: Session) -> None:
    """列宽 32 就是为这一条留的：id 取到 BIGINT 上限，号码也一位不少地留在归档值里。"""
    user = make_user(id=9223372036854775807, phonenumber="13800138000")
    session.add(user)
    session.commit()

    user.mark_deleted()

    assert user.phonenumber == f"13800138000#{user.id}"
    assert len(user.phonenumber) <= PHONE_COLUMN_LENGTH


def test_a_soft_deleted_row_is_still_there(session: Session) -> None:
    user = make_user()
    session.add(user)
    session.commit()
    user.mark_deleted()
    session.commit()

    assert session.scalars(select(User).where(User.del_flag == DelFlag.DELETED)).one() is user


def test_the_archived_name_stays_within_the_column(session: Session) -> None:
    """截断发生在原名那头，后缀必须完整保留，否则归档名可能重复。"""
    user = make_user(username="x" * 64)
    session.add(user)
    session.commit()

    user.mark_deleted()

    assert len(user.username) == 64
    assert user.username.endswith(f"#{user.id}")


def test_a_missing_contact_detail_stays_null(session: Session) -> None:
    """没填就是 NULL，不是 RuoYi 那样的空串。混着存的话，查"没填手机号的用户"要写两个条件。"""
    session.add(make_user())
    session.commit()

    stored = session.execute(text("SELECT email, phonenumber FROM sys_user")).one()
    assert stored == (None, None)


def test_the_first_account_is_the_super_admin(session: Session) -> None:
    session.add(make_user())
    session.commit()

    assert session.scalars(select(User)).one().is_super_admin


def test_any_other_account_is_not_the_super_admin(session: Session) -> None:
    """超管是固定 id，不是"第一个建的账号"，也不随租户走。"""
    session.add(make_user(id=2, tenant_id="000001"))
    session.commit()

    assert not session.scalars(select(User)).one().is_super_admin


def test_a_normal_account_may_log_in(session: Session) -> None:
    session.add(make_user())
    session.commit()

    session.scalars(select(User)).one().ensure_can_login()


def test_a_disabled_account_may_not_log_in(session: Session) -> None:
    session.add(make_user(status=Status.DISABLED))
    session.commit()

    with pytest.raises(UserDisabled):
        session.scalars(select(User)).one().ensure_can_login()


def test_an_unsaved_row_is_treated_as_disabled() -> None:
    """default 是 INSERT 时才写的，没落库的对象 status 还是 None。判成停用是安全的那一边。"""
    with pytest.raises(UserDisabled):
        make_user().ensure_can_login()
