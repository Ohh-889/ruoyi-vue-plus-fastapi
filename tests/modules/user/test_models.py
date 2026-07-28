import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.infra.db.mixins import DelFlag
from app.modules.user.constants import Sex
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
