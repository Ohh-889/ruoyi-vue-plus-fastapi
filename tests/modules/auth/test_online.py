"""在线会话用例：管理端强退，和全站在线列表。

自助那几条（查自己的设备、下线自己的某一台）留在 test_login.py：它们验的是登录、续签、
登出在设备列表上留下什么，拆开看不出因果。

会话要先真的登进来才有得查，所以这里同时用 `service` 和 `online` 两个 fixture。它们共用
同一个令牌仓储（跑在 fakeredis 上），看到的是同一批设备。
"""

from __future__ import annotations

import pytest

from app.core.pagination import PageWindow
from app.modules.auth.exceptions import NotAuthenticated
from app.modules.auth.journal import Caller
from app.modules.auth.online import DeviceFilter, OnlineService
from app.modules.auth.service import AuthService

from .conftest import ALICE
from .test_login import a_login

# 只关心筛选结果、不关心翻页的用例统一用它，省得每条都写一遍分页参数
_FIRST_PAGE = PageWindow(current=1, size=10)

# --- 管理端强退 ---------------------------------------------------------------


async def test_kicking_an_account_takes_down_all_of_its_devices(
    service: AuthService, online: OnlineService
) -> None:
    """停用账号、管理员强退都走这一条，不用等一个访问令牌的有效期。"""
    phone = await service.login(a_login())
    laptop = await service.login(a_login())

    kicked = await online.kick_user(ALICE.tenant_id, ALICE.id)

    assert kicked == 2
    for stale in (phone, laptop):
        with pytest.raises(NotAuthenticated):
            await service.resolve(stale.access_token)


async def test_kicking_an_account_that_is_not_online_is_not_an_error(
    online: OnlineService,
) -> None:
    assert await online.kick_user(ALICE.tenant_id, ALICE.id) == 0


async def test_an_admin_sees_someone_elses_devices(
    service: AuthService, online: OnlineService
) -> None:
    """管理端按账号查，拿到的和本人看到的是同一批设备。"""
    await service.login(a_login())

    devices = await online.list_user_devices(ALICE.tenant_id, ALICE.id)

    assert len(devices) == 1
    assert devices[0].device.username == ALICE.username


async def test_a_device_remembers_which_department_logged_in(
    service: AuthService, online: OnlineService
) -> None:
    """登录时不把部门记进设备，在线列表就只能从查询者身上取，管理端那张表整列是空的。"""
    await service.login(a_login())

    devices = await online.list_user_devices(ALICE.tenant_id, ALICE.id)

    assert devices[0].device.dept_name == ALICE.dept_name


# --- 全站在线列表 -------------------------------------------------------------


async def test_the_tenant_list_covers_every_account(
    service: AuthService, online: OnlineService
) -> None:
    """管理端那张列表按租户读，一次拿到所有人的会话。"""
    await service.login(a_login())
    await service.login(a_login())

    page = await online.list_tenant_devices(ALICE.tenant_id, DeviceFilter(), _FIRST_PAGE)

    assert page.total == 2
    assert len(page.records) == 2


async def test_the_tenant_list_pages(service: AuthService, online: OnlineService) -> None:
    for _ in range(3):
        await service.login(a_login())

    page = await online.list_tenant_devices(
        ALICE.tenant_id, DeviceFilter(), PageWindow(current=2, size=2)
    )

    assert page.total == 3
    assert len(page.records) == 1


async def test_the_tenant_list_filters_by_ip(service: AuthService, online: OnlineService) -> None:
    await service.login(a_login(), caller=Caller(ip="10.0.0.1"))
    await service.login(a_login(), caller=Caller(ip="10.0.0.2"))

    page = await online.list_tenant_devices(
        ALICE.tenant_id, DeviceFilter(ip="10.0.0.2"), _FIRST_PAGE
    )

    assert page.total == 1
    assert page.records[0].device.ip == "10.0.0.2"


async def test_the_tenant_list_filters_by_username(
    service: AuthService, online: OnlineService
) -> None:
    await service.login(a_login())

    hit = await online.list_tenant_devices(
        ALICE.tenant_id, DeviceFilter(username=ALICE.username), _FIRST_PAGE
    )
    miss = await online.list_tenant_devices(
        ALICE.tenant_id, DeviceFilter(username="nobody"), _FIRST_PAGE
    )

    assert hit.total == 1
    assert miss.total == 0


async def test_a_kicked_session_leaves_the_tenant_list(
    service: AuthService, online: OnlineService
) -> None:
    """两份索引都要维护。漏掉租户那份，被踢的会话会一直挂在管理端的列表上。"""
    await service.login(a_login())
    laptop = await service.login(a_login())
    me = await service.resolve(laptop.access_token)

    await online.kick_other_devices(me)

    page = await online.list_tenant_devices(ALICE.tenant_id, DeviceFilter(), _FIRST_PAGE)
    assert [record.sid for record in page.records] == [me.sid]


async def test_logging_out_leaves_the_tenant_list(
    service: AuthService, online: OnlineService
) -> None:
    token = await service.login(a_login())

    await service.logout(token.access_token)

    assert (
        await online.list_tenant_devices(ALICE.tenant_id, DeviceFilter(), _FIRST_PAGE)
    ).total == 0
