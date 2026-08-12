"""数据权限条件的拼接。

模型建在这个文件里而不是借用业务模块的：这里验的是"给了这两列会拼出什么条件"，用真实模型会
把业务表的索引、软删除和租户列一起拖进来。各模块的查询到底标没标，由那些模块自己的
`test_data_scope.py` 验。
"""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import BigInteger, String, func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.pool import StaticPool

from app.core.data_scope import RoleScope, data_scope
from app.infra.db.data_scope import DataScopeColumns, apply_data_scope


class Base(DeclarativeBase):
    pass


class Doc(Base):
    __tablename__ = "doc"

    id: Mapped[int] = mapped_column(primary_key=True)
    dept_id: Mapped[int | None] = mapped_column(BigInteger)
    create_by: Mapped[int | None] = mapped_column(BigInteger)
    title: Mapped[str] = mapped_column(String(20))


BOTH = DataScopeColumns(dept=Doc.dept_id, user=Doc.create_by)
DEPT_ONLY = DataScopeColumns(dept=Doc.dept_id)


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        opened.add_all(
            [
                Doc(id=1, dept_id=100, create_by=1, title="总部的"),
                Doc(id=2, dept_id=101, create_by=2, title="研发部的"),
                Doc(id=3, dept_id=102, create_by=1, title="市场部的，我建的"),
                Doc(id=4, dept_id=None, create_by=None, title="没有归属的"),
            ]
        )
        await opened.commit()
        yield opened

    await engine.dispose()


async def visible(session: AsyncSession, columns: DataScopeColumns = BOTH) -> list[int]:
    return list((await session.scalars(apply_data_scope(select(Doc.id), columns))).all())


async def test_nothing_is_filtered_without_a_scope(session: AsyncSession) -> None:
    assert await visible(session) == [1, 2, 3, 4]


async def test_an_empty_scope_is_not_a_filter(session: AsyncSession) -> None:
    """一个角色都没挂的账号不受限，和 RuoYi 遍历空角色集合之后返回空串一致。"""
    with data_scope(()):
        assert await visible(session) == [1, 2, 3, 4]


async def test_a_department_scope_keeps_only_those_departments(session: AsyncSession) -> None:
    with data_scope((RoleScope(dept_ids=(100, 102)),)):
        assert await visible(session) == [1, 3]


async def test_a_self_scope_keeps_only_the_rows_that_person_created(session: AsyncSession) -> None:
    with data_scope((RoleScope(user_id=1),)):
        assert await visible(session) == [1, 3]


async def test_a_department_or_self_scope_unions_the_two(session: AsyncSession) -> None:
    """对应 RuoYi 第 6 种范围，模板里那两段是 OR 连起来的。"""
    with data_scope((RoleScope(dept_ids=(101,), user_id=1),)):
        assert await visible(session) == [1, 2, 3]


async def test_an_empty_department_list_hides_everything(session: AsyncSession) -> None:
    """自定义数据权限一个部门都没勾。RuoYi 那边 getRoleCustom 返回 "-1"，条件同样恒假。"""
    with data_scope((RoleScope(dept_ids=()),)):
        assert await visible(session) == []


async def test_a_scope_the_table_cannot_express_hides_everything(session: AsyncSession) -> None:
    """一张没有归属人那一列的表碰上"仅本人"，对应 RuoYi 匹配不上模板时走的 elseSql。"""
    with data_scope((RoleScope(user_id=1),)):
        assert await visible(session, DEPT_ONLY) == []


async def test_several_roles_are_unioned(session: AsyncSession) -> None:
    """多个角色之间取并集：两边看得见的数据他都该看得见。"""
    with data_scope((RoleScope(dept_ids=(100,)), RoleScope(user_id=2))):
        assert await visible(session) == [1, 2]


async def test_the_filter_survives_a_count_subquery(session: AsyncSession) -> None:
    """分页的总数是从原语句 subquery 出来的，条件必须跟着进去。

    漏了的话列表只回三条而总数写着四条，翻到第二页是空的。
    """
    with data_scope((RoleScope(dept_ids=(100,)),)):
        stmt = apply_data_scope(select(Doc), BOTH)
        total = await session.scalar(select(func.count()).select_from(stmt.subquery()))

    assert total == 1
