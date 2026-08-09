"""租户套餐的用例：查、写、以及删之前那两道闸。"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageWindow
from app.infra.db.mixins import DelFlag
from app.modules.tenant.dto import TenantPackageDraft
from app.modules.tenant.exceptions import (
    TenantPackageInUse,
    TenantPackageNameTaken,
    TenantPackageNotFound,
)
from app.modules.tenant.listing import TenantPackageCriteria
from app.modules.tenant.models import TenantPackage
from app.modules.tenant.repository import TenantPackageRepository, TenantRepository
from app.modules.tenant.service import TenantPackageService
from app.shared.enums import Status
from tests.modules.tenant.conftest import make_tenant


@pytest.fixture
def packages(session: AsyncSession) -> TenantPackageService:
    return TenantPackageService(
        session, TenantPackageRepository(session), TenantRepository(session)
    )


def a_draft(**overrides: object) -> TenantPackageDraft:
    defaults: dict[str, object] = {"package_name": "标准版", "menu_ids": (1, 2, 3)}
    return TenantPackageDraft(**(defaults | overrides))  # type: ignore[arg-type]


async def seed_packages(session: AsyncSession) -> None:
    session.add_all(
        [
            TenantPackage(id=1, package_name="标准版", menu_ids="1,2"),
            TenantPackage(id=2, package_name="标准增强版", status=Status.DISABLED),
            TenantPackage(id=3, package_name="旗舰版"),
            TenantPackage(id=4, package_name="已下架", del_flag=DelFlag.DELETED),
        ]
    )
    await session.commit()


# --- 查询 -------------------------------------------------------------------


async def test_the_name_filter_is_a_partial_match(
    session: AsyncSession, packages: TenantPackageService
) -> None:
    await seed_packages(session)

    result = await packages.list_packages(
        TenantPackageCriteria(package_name="标准"), PageWindow(1, 10)
    )

    assert [view.package_name for view in result.records] == ["标准版", "标准增强版"]


async def test_soft_deleted_packages_stay_out_of_the_list(
    session: AsyncSession, packages: TenantPackageService
) -> None:
    await seed_packages(session)

    result = await packages.list_packages(TenantPackageCriteria(), PageWindow(1, 10))

    assert "已下架" not in [view.package_name for view in result.records]


async def test_the_dropdown_only_offers_enabled_packages(
    session: AsyncSession, packages: TenantPackageService
) -> None:
    """停用的套餐存在的意义就是不让人再往上挂新租户。"""
    await seed_packages(session)

    options = await packages.options()

    assert [option.package_name for option in options] == ["标准版", "旗舰版"]


async def test_the_detail_view_parses_the_menu_ids(
    session: AsyncSession, packages: TenantPackageService
) -> None:
    """逗号串是存储形状，用例交出去的是解析好的列表。"""
    await seed_packages(session)

    view = await packages.get(1)

    assert view.menu_ids == [1, 2]


async def test_an_unknown_package_is_a_not_found(packages: TenantPackageService) -> None:
    with pytest.raises(TenantPackageNotFound):
        await packages.get(404)


async def test_export_pages_stop_when_the_table_runs_out(
    session: AsyncSession, packages: TenantPackageService
) -> None:
    await seed_packages(session)

    pages = [page async for page in packages.iter_export_pages(TenantPackageCriteria(), size=2)]

    assert [len(page) for page in pages] == [2, 1]


# --- 新增与修改 -------------------------------------------------------------


async def test_creating_stores_the_menu_ids_as_a_comma_string(
    session: AsyncSession, packages: TenantPackageService
) -> None:
    view = await packages.create(a_draft())

    row = await session.get(TenantPackage, view.id)

    assert row is not None
    assert row.menu_ids == "1,2,3"


async def test_creating_without_menus_stores_an_empty_string(
    session: AsyncSession, packages: TenantPackageService
) -> None:
    """空串而不是 NULL：前端拿到 null 要多判一次，而这一列没有"没设置过"这种状态。"""
    view = await packages.create(a_draft(menu_ids=()))

    row = await session.get(TenantPackage, view.id)

    assert row is not None
    assert row.menu_ids == ""


async def test_a_duplicate_name_is_refused(
    session: AsyncSession, packages: TenantPackageService
) -> None:
    await seed_packages(session)

    with pytest.raises(TenantPackageNameTaken):
        await packages.create(a_draft(package_name="旗舰版"))


async def test_a_soft_deleted_name_can_be_reused(
    session: AsyncSession, packages: TenantPackageService
) -> None:
    """套餐名不像租户编号那样会让新旧数据串在一起，删了就该腾出来。"""
    await seed_packages(session)

    view = await packages.create(a_draft(package_name="已下架"))

    assert view.package_name == "已下架"


async def test_updating_keeps_its_own_name_available(
    session: AsyncSession, packages: TenantPackageService
) -> None:
    """改自己的时候要把自己排除掉，否则改个备注都会被自己的名字挡下来。"""
    await seed_packages(session)

    view = await packages.update(1, a_draft(package_name="标准版", remark="改了备注"))

    assert (view.package_name, view.remark) == ("标准版", "改了备注")


async def test_updating_takes_a_name_held_by_another_package(
    session: AsyncSession, packages: TenantPackageService
) -> None:
    await seed_packages(session)

    with pytest.raises(TenantPackageNameTaken):
        await packages.update(1, a_draft(package_name="旗舰版"))


async def test_updating_an_unknown_package_is_a_not_found(
    packages: TenantPackageService,
) -> None:
    with pytest.raises(TenantPackageNotFound):
        await packages.update(404, a_draft())


async def test_updating_replaces_the_whole_menu_list(
    session: AsyncSession, packages: TenantPackageService
) -> None:
    """整体替换，不是往上加：套餐缩水时取消勾选的菜单必须真的掉下去。"""
    await seed_packages(session)

    view = await packages.update(1, a_draft(menu_ids=(9,)))

    assert view.menu_ids == [9]


async def test_status_change_touches_nothing_else(
    session: AsyncSession, packages: TenantPackageService
) -> None:
    await seed_packages(session)

    view = await packages.change_status(1, Status.DISABLED)

    assert (view.status, view.menu_ids) == (Status.DISABLED, [1, 2])


# --- 删除 -------------------------------------------------------------------


async def test_deleting_marks_the_rows_deleted(
    session: AsyncSession, packages: TenantPackageService
) -> None:
    await seed_packages(session)

    await packages.delete([1, 3])
    rows = [await session.get(TenantPackage, package_id) for package_id in (1, 3)]

    assert [row.del_flag for row in rows if row is not None] == [DelFlag.DELETED] * 2


async def test_one_missing_id_cancels_the_whole_batch(
    session: AsyncSession, packages: TenantPackageService
) -> None:
    """勾中的套餐已经不在库里说明列表页的数据过期了，静默成功会让人以为删掉了别的东西。"""
    await seed_packages(session)

    with pytest.raises(TenantPackageNotFound):
        await packages.delete([1, 404])
    row = await session.get(TenantPackage, 1)

    assert row is not None
    assert row.del_flag == DelFlag.EXISTS


async def test_a_package_still_held_by_a_tenant_cannot_be_deleted(
    session: AsyncSession, packages: TenantPackageService
) -> None:
    await seed_packages(session)
    session.add(make_tenant("000001", id=2, package_id=3))
    await session.commit()

    with pytest.raises(TenantPackageInUse) as caught:
        await packages.delete([1, 3])

    assert caught.value.package_ids == [3]


async def test_a_deleted_tenant_no_longer_holds_its_package(
    session: AsyncSession, packages: TenantPackageService
) -> None:
    """那家租户已经没人登得进去，再拦着不让删套餐没有意义。"""
    await seed_packages(session)
    session.add(make_tenant("000001", id=2, package_id=3, del_flag=DelFlag.DELETED))
    await session.commit()

    await packages.delete([3])
    row = await session.get(TenantPackage, 3)

    assert row is not None
    assert row.del_flag == DelFlag.DELETED
