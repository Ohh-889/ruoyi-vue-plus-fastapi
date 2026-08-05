"""SQLAlchemy 分页查询。

这里只处理所有数据库分页都相同的部分：统计总数、应用窗口、组装结果。筛选、联表、数据权限和
稳定排序仍由业务模块声明；复杂查询可以传自己的 count 语句，避免 join 重复行把总数放大。
"""

from __future__ import annotations

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow


async def paginate_scalars[T](
    session: AsyncSession,
    statement: Select[tuple[T]],
    window: PageWindow,
    *,
    count_statement: Select[tuple[int]] | None = None,
) -> PageResult[T]:
    """分页执行只返回一个实体或一个标量列的查询。"""
    if count_statement is None:
        count_statement = select(func.count()).select_from(
            statement.order_by(None).limit(None).offset(None).subquery()
        )

    total = int(await session.scalar(count_statement) or 0)
    if total == 0:
        return PageResult(records=[], total=0)

    page_statement = statement.offset(window.offset).limit(window.size)
    records = list((await session.scalars(page_statement)).all())
    return PageResult(records=records, total=total)
