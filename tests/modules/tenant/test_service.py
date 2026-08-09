"""用例入口的测试，连内存 sqlite。

规则本体在 `Tenant` 上，这里验的是"取哪一行、按什么顺序调"。
"""

from __future__ import annotations

from dataclasses import asdict

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.tenant.exceptions import (
    TenantAccountLimitReached,
    TenantDisabled,
    TenantExpired,
    TenantNotFound,
    TenantPackageNotFound,
)
from app.modules.tenant.models import TenantPackage
from app.modules.tenant.repository import TenantPackageRepository, TenantRepository
from app.modules.tenant.service import TenantService
from app.shared.enums import Status

from .conftest import days_ago, make_tenant


async def test_a_normal_tenant_accepts_a_new_user(
    service: TenantService, session: AsyncSession
) -> None:
    session.add(make_tenant())
    await session.commit()

    await service.ensure_can_accept_new_user("000000", 3)


async def test_an_unknown_tenant_is_rejected(service: TenantService) -> None:
    with pytest.raises(TenantNotFound):
        await service.ensure_can_accept_new_user("999999", 0)


async def test_a_soft_deleted_tenant_is_gone_for_good(
    service: TenantService, session: AsyncSession
) -> None:
    """租户编号不许复用，删掉的那行也不能拿来收新用户。"""
    tenant = make_tenant()
    session.add(tenant)
    await session.commit()
    tenant.mark_deleted()
    await session.commit()

    with pytest.raises(TenantNotFound):
        await service.ensure_can_accept_new_user("000000", 0)


async def test_a_disabled_tenant_is_rejected(service: TenantService, session: AsyncSession) -> None:
    session.add(make_tenant(status=Status.DISABLED))
    await session.commit()

    with pytest.raises(TenantDisabled):
        await service.ensure_can_accept_new_user("000000", 0)


async def test_an_expired_tenant_is_rejected(service: TenantService, session: AsyncSession) -> None:
    session.add(make_tenant(expire_time=days_ago(1)))
    await session.commit()

    with pytest.raises(TenantExpired):
        await service.ensure_can_accept_new_user("000000", 0)


async def test_a_full_tenant_is_rejected(service: TenantService, session: AsyncSession) -> None:
    session.add(make_tenant(account_count=2))
    await session.commit()

    with pytest.raises(TenantAccountLimitReached):
        await service.ensure_can_accept_new_user("000000", 2)


async def test_an_unlimited_tenant_never_fills_up(
    service: TenantService, session: AsyncSession
) -> None:
    """account_count 是 -1，拿它直接比大小的话第一个用户就会被挡下。"""
    session.add(make_tenant())
    await session.commit()

    await service.ensure_can_accept_new_user("000000", 10_000)


async def test_being_disabled_wins_over_having_room(
    service: TenantService, session: AsyncSession
) -> None:
    session.add(make_tenant(status=Status.DISABLED, account_count=100))
    await session.commit()

    with pytest.raises(TenantDisabled):
        await service.ensure_can_accept_new_user("000000", 0)


# --- 登录和续签走的那一道 -----------------------------------------------------


async def test_a_normal_tenant_is_usable(service: TenantService, session: AsyncSession) -> None:
    session.add(make_tenant())
    await session.commit()

    await service.ensure_usable("000000")


async def test_an_unknown_tenant_is_not_usable(service: TenantService) -> None:
    with pytest.raises(TenantNotFound):
        await service.ensure_usable("000009")


async def test_a_disabled_tenant_is_not_usable(
    service: TenantService, session: AsyncSession
) -> None:
    session.add(make_tenant(status=Status.DISABLED))
    await session.commit()

    with pytest.raises(TenantDisabled):
        await service.ensure_usable("000000")


async def test_an_expired_tenant_is_not_usable(
    service: TenantService, session: AsyncSession
) -> None:
    session.add(make_tenant(expire_time=days_ago(1)))
    await session.commit()

    with pytest.raises(TenantExpired):
        await service.ensure_usable("000000")


# --- 登录页的下拉框 -----------------------------------------------------------


async def test_the_dropdown_is_off_when_the_deployment_is_single_tenant(
    session: AsyncSession,
) -> None:
    """关掉多租户时一次库都不查，前端据此不显示下拉框。"""
    session.add(make_tenant())
    await session.commit()
    single = TenantService(
        TenantRepository(session), TenantPackageRepository(session), enabled=False
    )

    choices = await single.list_choices(host="example.com", unrestricted=False)

    assert choices.enabled is False
    assert choices.options == []


async def test_the_dropdown_lists_every_tenant_when_none_binds_a_domain(
    service: TenantService, session: AsyncSession
) -> None:
    """多数部署不给租户配域名，这时候筛出空列表等于谁都登不进去。"""
    session.add(make_tenant("000000", company_name="总部"))
    session.add(make_tenant("000001", company_name="分公司"))
    await session.commit()

    choices = await service.list_choices(host="admin.example.com", unrestricted=False)

    assert choices.enabled is True
    assert [option.tenant_id for option in choices.options] == ["000000", "000001"]


async def test_a_bound_domain_narrows_the_dropdown_to_that_tenant(
    service: TenantService, session: AsyncSession
) -> None:
    session.add(make_tenant("000000", company_name="总部", domain="hq.example.com"))
    session.add(make_tenant("000001", company_name="分公司", domain="branch.example.com"))
    await session.commit()

    choices = await service.list_choices(host="branch.example.com", unrestricted=False)

    assert [option.tenant_id for option in choices.options] == ["000001"]


async def test_the_domain_is_matched_case_insensitively(
    service: TenantService, session: AsyncSession
) -> None:
    """域名本来就不区分大小写，配置里写成 Branch.Example.com 不该让人登不进去。"""
    session.add(make_tenant("000001", domain="Branch.Example.com"))
    await session.commit()

    choices = await service.list_choices(host="branch.example.com", unrestricted=False)

    assert [option.tenant_id for option in choices.options] == ["000001"]


async def test_a_super_admin_sees_every_tenant_on_any_domain(
    service: TenantService, session: AsyncSession
) -> None:
    """超管在别家的域名下也要能进，否则他管不了那家租户。"""
    session.add(make_tenant("000000", domain="hq.example.com"))
    session.add(make_tenant("000001", domain="branch.example.com"))
    await session.commit()

    choices = await service.list_choices(host="branch.example.com", unrestricted=True)

    assert [option.tenant_id for option in choices.options] == ["000000", "000001"]


async def test_a_disabled_tenant_still_shows_up(
    service: TenantService, session: AsyncSession
) -> None:
    """选中它的人会在登录时看到"租户已停用"，比下拉框里凭空少一家好排查。"""
    session.add(make_tenant("000001", status=Status.DISABLED))
    await session.commit()

    choices = await service.list_choices(host=None, unrestricted=False)

    assert [option.tenant_id for option in choices.options] == ["000001"]


async def test_a_soft_deleted_tenant_is_not_offered(
    service: TenantService, session: AsyncSession
) -> None:
    tenant = make_tenant("000001")
    session.add(tenant)
    await session.commit()
    tenant.mark_deleted()
    await session.commit()

    choices = await service.list_choices(host=None, unrestricted=False)

    assert choices.options == []


async def test_the_dropdown_carries_only_what_the_login_page_needs(
    service: TenantService, session: AsyncSession
) -> None:
    """联系人、电话这些不给出去：这个接口不要凭据，多一个字段就是多一条能被匿名抓走的信息。"""
    session.add(
        make_tenant(
            "000001",
            company_name="分公司",
            domain="branch.example.com",
            contact_user_name="张三",
            contact_phone="13800138000",
        )
    )
    await session.commit()

    (option,) = (await service.list_choices(host=None, unrestricted=False)).options

    assert asdict(option) == {
        "tenant_id": "000001",
        "company_name": "分公司",
        "domain": "branch.example.com",
    }


async def test_an_unset_company_name_comes_back_as_an_empty_string(
    service: TenantService, session: AsyncSession
) -> None:
    """两列都可空，给 null 的话前端每处显示都要判一次。"""
    session.add(make_tenant("000001"))
    await session.commit()

    (option,) = (await service.list_choices(host=None, unrestricted=False)).options

    assert (option.company_name, option.domain) == ("", "")


async def test_a_package_reports_the_menus_it_contains(
    service: TenantService, session: AsyncSession
) -> None:
    session.add(
        TenantPackage(id=1, package_name="标准版", menu_ids="1,100,101", menu_check_strictly=False)
    )
    await session.commit()

    selection = await service.package_menu_selection(1)

    assert selection.menu_ids == [1, 100, 101]
    assert selection.check_strictly is False


async def test_an_unknown_package_has_no_menus(service: TenantService) -> None:
    with pytest.raises(TenantPackageNotFound):
        await service.package_menu_selection(404)
