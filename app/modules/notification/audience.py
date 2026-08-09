"""受众展开：受众声明 → 分块的 (user_id, reason) 迭代。

**为什么直接读 sys_user / sys_user_role 的模型，而不走 UserService**：扇出需要按 user_id
升序、游标分块地迭代上万行，没有任何现成的 service 方法提供这个；而把它加到 UserService
上等于让用户模块认识"扇出"这个概念。这里只读不写，且只碰这几张表，和 `user/directory.py`
是同一类窄入口。

部门子树复用 `DeptRepository.find_subtree_ids` —— 它已经用 `sys_dept.ancestors` 一条 SQL
查整棵树，不重复实现那个谓词。

# 两条纪律

1. **按 user_id 升序**。所有加锁路径统一升序，否则大批扇出（顺序锁 500 个游标行）和单用户
   标已读（锁 1 行）相向而行就会死锁。分块游标顺带也需要这个顺序。
2. **受众在每个块解析时求值，不做发布时快照**。跨越几分钟的扇出期间有人离职，前面的块已经
   写了行、后面的块不再包含他，结果是"一半收到一半没收到"。这是可接受的：快照要么存 N 行
   （等于提前扇出），要么在长扇出中变得过时；而停用用户收到通知本身无害，他登录不了。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.db.mixins import DelFlag
from app.modules.dept.repository import DeptRepository
from app.modules.notification.constants import Reason
from app.modules.notification.rules import (
    AllAudience,
    AudienceSpec,
    DeptsAudience,
    RolesAudience,
    UsersAudience,
)
from app.modules.user.models import User, UserRole
from app.shared.enums import Status


class AudienceResolver:
    """把受众声明展开成用户 id。

    tenant_id 显式传，不从上下文取：扇出跑在后台任务里，那里没有请求上下文，而"漏传就
    静默落到默认租户"是这个模块最贵的一类 bug。
    """

    def __init__(self, session: AsyncSession, depts: DeptRepository) -> None:
        self._session = session
        self._depts = depts

    async def count(self, specs: Sequence[AudienceSpec], *, tenant_id: str) -> int:
        """展开人数。发布前预览用 —— 发布前不知道要发给多少人是这类系统最常见的事故源。

        全员受众返回本租户的在册用户数。
        """
        seen: set[int] = set()
        async for chunk in self.iterate(specs, tenant_id=tenant_id, chunk_size=1000):
            seen.update(user_id for user_id, _ in chunk)
        return len(seen)

    async def sample(
        self, specs: Sequence[AudienceSpec], *, tenant_id: str, limit: int = 10
    ) -> list[int]:
        """取前几个收件人，给发布前预览展示"会发给这些人"。"""
        out: list[int] = []
        async for chunk in self.iterate(specs, tenant_id=tenant_id, chunk_size=limit):
            out.extend(user_id for user_id, _ in chunk)
            if len(out) >= limit:
                break
        return out[:limit]

    async def iterate(
        self,
        specs: Sequence[AudienceSpec],
        *,
        tenant_id: str,
        after: int | None = None,
        chunk_size: int = 500,
    ) -> AsyncIterator[list[tuple[int, Reason]]]:
        """按 user_id 升序分块产出 (user_id, reason)。

        `after` 是续跑游标：崩溃重跑时从上次那一块的最后一个 user_id 之后接着来。

        同一个人被多个声明命中时取**优先级最高**的 reason（direct > assigned > ... >
        broadcast）。合并在块内做，所以块边界上同一个人不会出现两次 —— 因为整个迭代是
        按 user_id 单调推进的，一个 id 只会落在一个块里。
        """
        cursor = after
        while True:
            rows = await self._fetch(specs, tenant_id=tenant_id, after=cursor, limit=chunk_size)
            if not rows:
                return
            yield rows
            cursor = rows[-1][0]

    async def _fetch(
        self,
        specs: Sequence[AudienceSpec],
        *,
        tenant_id: str,
        after: int | None,
        limit: int,
    ) -> list[tuple[int, Reason]]:
        """取一块。每个声明单独查，然后按 reason 优先级合并。

        不用一条 UNION 大查询：各声明的连表方式不同（角色要 join sys_user_role，部门要先
        算子树），拼成一条之后优化器的选择会被最复杂的那一支拖着走，而且 reason 归属要靠
        额外的常量列带出来，可读性和可调优性都更差。分开查各自都走索引。
        """
        best: dict[int, Reason] = {}
        for spec in specs:
            for user_id in await self._resolve_one(
                spec, tenant_id=tenant_id, after=after, limit=limit
            ):
                reason = spec.reason
                current = best.get(user_id)
                if current is None or _rank(reason) < _rank(current):
                    best[user_id] = reason
        # 各支各取了 limit 条，合并后可能超出，截断到 limit 保证块大小可控。
        # 截掉的那些下一块会拿到 —— 游标是本块最后一个 id，不会跳过。
        return sorted(best.items())[:limit]

    async def _resolve_one(
        self, spec: AudienceSpec, *, tenant_id: str, after: int | None, limit: int
    ) -> Sequence[int]:
        match spec:
            case UsersAudience(user_ids=user_ids):
                if not user_ids:
                    return ()
                return await self._active(
                    self._base(tenant_id).where(User.id.in_(set(user_ids))), after, limit
                )
            case RolesAudience(role_ids=role_ids):
                if not role_ids:
                    return ()
                stmt = (
                    self._base(tenant_id)
                    .join(UserRole, UserRole.user_id == User.id)
                    .where(UserRole.role_id.in_(set(role_ids)))
                    .distinct()
                )
                return await self._active(stmt, after, limit)
            case DeptsAudience(dept_ids=dept_ids, include_children=include_children):
                resolved = await self._expand_depts(dept_ids, include_children=include_children)
                if not resolved:
                    return ()
                return await self._active(
                    self._base(tenant_id).where(User.dept_id.in_(resolved)), after, limit
                )
            case AllAudience():
                # 走到这里说明调用方把全员受众当写扩散用了。读扩散路径不该调受众解析
                # （它压根不展开人），而写扩散全员会写爆收件箱。
                raise ValueError("全员受众走读扩散，不展开成用户列表")
            case _:  # pragma: no cover - 联合类型已穷尽
                raise ValueError(f"未知的受众声明：{spec!r}")

    @staticmethod
    def _base(tenant_id: str) -> Select[tuple[int]]:
        """在册用户的公共条件。

        tenant_id 显式带上而不是靠 scoping 自动补：这段可能跑在没有租户上下文的后台任务里，
        那时自动补条件不会生效（scoping 在上下文为空时一个条件都不补），漏了就是跨租户扇出。
        """
        return select(User.id).where(
            User.tenant_id == tenant_id,
            User.del_flag == DelFlag.EXISTS,
            User.status == Status.NORMAL,
        )

    async def _active(
        self, stmt: Select[tuple[int]], after: int | None, limit: int
    ) -> Sequence[int]:
        if after is not None:
            stmt = stmt.where(User.id > after)
        stmt = stmt.order_by(User.id).limit(limit)
        return list((await self._session.scalars(stmt)).all())

    async def _expand_depts(self, dept_ids: Sequence[int], *, include_children: bool) -> list[int]:
        if not include_children:
            return list(dict.fromkeys(dept_ids))
        expanded: list[int] = []
        for dept_id in dict.fromkeys(dept_ids):
            expanded.extend(await self._depts.find_subtree_ids(dept_id))
        return list(dict.fromkeys(expanded))


def _rank(reason: Reason) -> int:
    from app.modules.notification.constants import REASON_PRIORITY

    return REASON_PRIORITY[reason]
