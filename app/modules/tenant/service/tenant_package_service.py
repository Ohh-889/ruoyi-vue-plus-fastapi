"""租户套餐的增删改查。一次调用一个事务。

和 `TenantAdminService` 分开：套餐只碰自己那张表，加一次"有没有租户在用"的点查，凑进去会让
它跟着拖上开通租户要的那五个上下文。

**改套餐内容不会重算已经挂在它上面的租户**，和 RuoYi 一致：菜单变了要管理员显式点一次
`GET /system/tenant/syncTenantPackage`。自动重算的话，改一个套餐可能悄悄改掉几百家租户的
权限，而操作日志上只有一条"修改套餐"。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow
from app.modules.tenant.constants import EXPORT_PAGE_SIZE
from app.modules.tenant.dto import TenantPackageDraft, TenantPackageOption, TenantPackageView
from app.modules.tenant.exceptions import (
    TenantPackageInUse,
    TenantPackageNameTaken,
    TenantPackageNotFound,
)
from app.modules.tenant.listing import TenantPackageCriteria
from app.modules.tenant.models import TenantPackage
from app.modules.tenant.repository import TenantPackageRepository, TenantRepository
from app.shared.enums import Status


class TenantPackageService:
    def __init__(
        self,
        session: AsyncSession,
        repository: TenantPackageRepository,
        tenants: TenantRepository,
    ) -> None:
        self._session = session
        self._repository = repository
        # 只用来问"这个套餐还有没有租户在用"。套餐自己不认识租户表的其余部分。
        self._tenants = tenants

    async def list_packages(
        self, criteria: TenantPackageCriteria, page: PageWindow
    ) -> PageResult[TenantPackageView]:
        """分页查套餐。"""
        result = await self._repository.page(criteria, page)
        return result.map(TenantPackageView.from_row)

    async def iter_export_pages(
        self, criteria: TenantPackageCriteria, *, size: int = EXPORT_PAGE_SIZE
    ) -> AsyncIterator[list[TenantPackageView]]:
        """按页交出导出数据，整张表不同时进内存。

        翻页方式和租户导出一样是 offset，页边界上的重复或遗漏见 `TenantService`。
        """
        current = 1
        while True:
            result = await self.list_packages(criteria, PageWindow(current, size))
            if not result.records:
                return
            yield result.records
            if current * size >= result.total:
                return
            current += 1

    async def options(self) -> list[TenantPackageOption]:
        """新增租户时那个套餐下拉框，只给状态正常的。"""
        return [
            TenantPackageOption(id=package.id, package_name=package.package_name)
            for package in await self._repository.list_enabled()
        ]

    async def get(self, package_id: int) -> TenantPackageView:
        """按主键取一个套餐，没有就抛 `TenantPackageNotFound`。"""
        return TenantPackageView.from_row(await self._require(package_id))

    async def create(self, draft: TenantPackageDraft) -> TenantPackageView:
        """新增套餐。"""
        await self._ensure_name_free(draft.package_name, exclude_id=None)

        row = draft.apply_to(TenantPackage())
        await self._repository.add(row)
        await self._session.commit()
        # 回读一次才有 created_at，理由同 `TenantAdminService.create`：MySQL 不支持
        # INSERT ... RETURNING，不显式取的话读它会在异步下抛 MissingGreenlet，而那时行已经
        # 提交，客户端拿到 500 但套餐其实建成功了。
        await self._session.refresh(row)
        return TenantPackageView.from_row(row)

    async def update(self, package_id: int, draft: TenantPackageDraft) -> TenantPackageView:
        """改套餐。菜单变了不连带重算租户，理由见模块开头。"""
        row = await self._require(package_id)
        await self._ensure_name_free(draft.package_name, exclude_id=package_id)

        draft.apply_to(row)
        await self._session.commit()
        return TenantPackageView.from_row(row)

    async def change_status(self, package_id: int, status: Status) -> TenantPackageView:
        """只改状态。

        停用不影响已经挂在这个套餐上的租户，它们的角色和菜单一个不动：停用的意思是"不许再往
        上挂新租户"，不是"收回已经给出去的权限"。
        """
        row = await self._require(package_id)

        row.status = status
        await self._session.commit()
        return TenantPackageView.from_row(row)

    async def delete(self, package_ids: Sequence[int]) -> None:
        """软删一批套餐。有一条过不了就整批都不删。

        还挂着租户的套餐删不掉：`sys_tenant.package_id` 没有外键，删掉之后那几家租户的套餐
        编号指向一行不存在的数据，下次同步套餐时才会以 404 的形式暴露出来。

        不存在的 id 抛 404 而不是静默跳过，理由同 `TenantAdminService.delete`。
        """
        rows = await self._repository.find_by_ids(package_ids)
        found = {row.id for row in rows}
        missing = [package_id for package_id in package_ids if package_id not in found]
        if missing:
            raise TenantPackageNotFound(missing[0])

        in_use = await self._tenants.package_ids_in_use(package_ids)
        if in_use:
            raise TenantPackageInUse(sorted(in_use))

        for row in rows:
            row.mark_deleted()
        await self._session.commit()

    async def _require(self, package_id: int) -> TenantPackage:
        row = await self._repository.find_by_id(package_id)
        if row is None:
            raise TenantPackageNotFound(package_id)
        return row

    async def _ensure_name_free(self, package_name: str, *, exclude_id: int | None) -> None:
        """套餐名称在套餐之间唯一。

        和企业名称一样只有这一道软检查，没有唯一索引：两个请求同时用同一个名字建套餐会一起
        通过，结果是下拉框里出现两个同名套餐。RuoYi 也只有这一道。
        """
        if await self._repository.exists_package_name(
            package_name=package_name, exclude_id=exclude_id
        ):
            raise TenantPackageNameTaken(package_name)
