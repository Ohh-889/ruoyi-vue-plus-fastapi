"""仓储的测试，连内存 sqlite。

验的是租户隔离和软删除这两个条件有没有真的带上——漏掉哪一条，表现都是"某几行莫名其妙
多出来或查不到"，只看返回值发现不了。
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageWindow, SortDirection, SortItem
from app.modules.user.listing import UserListFilter
from app.modules.user.repository import UserRepository
from app.shared.enums import Status

from .conftest import make_user


async def test_an_existing_account_name_is_found(
    repository: UserRepository, async_session: AsyncSession
) -> None:
    async_session.add(make_user())
    await async_session.commit()

    assert await repository.exists_by_username("000000", "alice")


async def test_the_same_name_in_another_tenant_does_not_count(
    repository: UserRepository, async_session: AsyncSession
) -> None:
    async_session.add(make_user(tenant_id="000001"))
    await async_session.commit()

    assert not await repository.exists_by_username("000000", "alice")


async def test_a_soft_deleted_account_frees_its_name(
    repository: UserRepository, async_session: AsyncSession
) -> None:
    user = make_user()
    async_session.add(user)
    await async_session.commit()
    user.mark_deleted()
    await async_session.commit()

    assert not await repository.exists_by_username("000000", "alice")


async def test_counting_only_sees_live_users_of_that_tenant(
    repository: UserRepository, async_session: AsyncSession
) -> None:
    deleted = make_user(username="carol")
    async_session.add_all([make_user(username="alice"), make_user(username="bob"), deleted])
    async_session.add(make_user(tenant_id="000001", username="dave"))
    await async_session.commit()
    deleted.mark_deleted()
    await async_session.commit()

    assert await repository.count_by_tenant("000000") == 2


async def test_counting_an_empty_tenant_gives_zero(repository: UserRepository) -> None:
    assert await repository.count_by_tenant("000000") == 0


async def test_adding_hands_back_the_generated_id(repository: UserRepository) -> None:
    """flush 之后 id 就得可读，用例要拿它返回给调用方。"""
    user = make_user()

    await repository.add(user)

    assert user.id is not None


async def test_user_list_filters_and_pages_in_primary_key_order(
    repository: UserRepository, async_session: AsyncSession
) -> None:
    async_session.add_all(
        [
            make_user(username="alice", nickname="研发一", status=Status.NORMAL),
            make_user(username="alicia", nickname="研发二", status=Status.NORMAL),
            make_user(username="bob", nickname="销售", status=Status.DISABLED),
        ]
    )
    await async_session.commit()

    page = await repository.page(
        UserListFilter(
            page=PageWindow(current=2, size=1),
            username="ali",
            status=Status.NORMAL,
        )
    )

    assert page.total == 2
    assert [user.username for user in page.records] == ["alicia"]


async def test_user_list_respects_department_and_excluded_ids(
    repository: UserRepository, async_session: AsyncSession
) -> None:
    first = make_user(username="alice", dept_id=100)
    second = make_user(username="bob", dept_id=101)
    outsider = make_user(username="carol", dept_id=200)
    async_session.add_all([first, second, outsider])
    await async_session.commit()

    page = await repository.page(
        UserListFilter(
            page=PageWindow(current=1, size=10),
            exclude_user_ids=(first.id,),
        ),
        dept_ids=[100, 101],
    )

    assert page.total == 1
    assert [user.username for user in page.records] == ["bob"]


async def test_user_list_applies_whitelisted_dynamic_sorting(
    repository: UserRepository, async_session: AsyncSession
) -> None:
    async_session.add_all(
        [
            make_user(username="alice"),
            make_user(username="carol"),
            make_user(username="bob"),
        ]
    )
    await async_session.commit()

    page = await repository.page(
        UserListFilter(
            page=PageWindow(current=1, size=10),
            sort=(SortItem(field="userName", direction=SortDirection.DESC),),
        )
    )

    assert [user.username for user in page.records] == ["carol", "bob", "alice"]
