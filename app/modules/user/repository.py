"""用户表的持久化。

租户隔离和软删除这两个条件没有全局过滤器，每条查询都要自己带上，所以它们只收敛在这个
文件里，语句就是下面这几条。

租户从参数传进来，不读 ContextVar：注册发生在登录之前，那时调用链上还没有租户上下文。
"""

from __future__ import annotations

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.db.mixins import DelFlag
from app.modules.user.models import User


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_username(self, tenant_id: str, username: str) -> User | None:
        """登录用，按租户内的账号名取整行，找不到返回 None。

        取的是整行不是几列：密码哈希和状态都要用，而调用方拿到的是实体，`ensure_can_login`
        这类规则才留在实体上。
        """
        stmt = select(User).where(
            User.tenant_id == tenant_id,
            User.username == username,
            User.del_flag == DelFlag.EXISTS,
        )
        return await self._session.scalar(stmt)

    async def find_by_email(self, tenant_id: str, email: str) -> User | None:
        """邮箱登录用，按租户内的邮箱取整行，找不到返回 None。

        邮箱列上没有唯一约束（RuoYi 的表结构就没有），同一个邮箱可能有多行。取第一行是
        为了不在登录路径上抛 MultipleResultsFound，代价是撞邮箱时登进哪个账号不确定。
        建唯一索引是解法，但那会卡住存量数据里已经重复的行。
        """
        stmt = (
            select(User)
            .where(
                User.tenant_id == tenant_id,
                User.email == email,
                User.del_flag == DelFlag.EXISTS,
            )
            .limit(1)
        )
        return await self._session.scalar(stmt)

    async def find_by_phone(self, tenant_id: str, phone: str) -> User | None:
        """手机验证码登录用，按租户内的手机号取整行，找不到返回 None。

        和邮箱一样没有唯一约束，同一个号码可能有多行，取第一行的理由见 find_by_email。
        """
        stmt = (
            select(User)
            .where(
                User.tenant_id == tenant_id,
                User.phonenumber == phone,
                User.del_flag == DelFlag.EXISTS,
            )
            .limit(1)
        )
        return await self._session.scalar(stmt)

    async def find_by_id(self, user_id: int) -> User | None:
        """按用户 id 取整行，找不到返回 None。

        不带租户条件：user_id 是全局唯一的主键，再按租户过滤只会在账号换过租户时把人查丢。
        """
        stmt = select(User).where(User.id == user_id, User.del_flag == DelFlag.EXISTS)
        return await self._session.scalar(stmt)

    async def touch_login(self, user_id: int, ip: str | None) -> None:
        """记一次最后登录的 IP 和时间，不提交。

        时间取数据库的 CURRENT_TIMESTAMP，和 created_at / updated_at 用同一个时钟。应用侧
        算好再传的话，多个节点之间的时钟差会直接写进这一列，排查登录问题时对不上。
        """
        await self._session.execute(
            update(User).where(User.id == user_id).values(login_ip=ip, login_date=func.now())
        )

    async def exists_by_username(self, tenant_id: str, username: str) -> bool:
        stmt = (
            select(User.id)
            .where(
                User.tenant_id == tenant_id,
                User.username == username,
                User.del_flag == DelFlag.EXISTS,
            )
            .limit(1)
        )
        return await self._session.scalar(stmt) is not None

    async def count_by_tenant(self, tenant_id: str) -> int:
        """租户下还活着的用户数。租户人数上限按这个数算，删掉的账号要腾出名额。"""
        stmt = (
            select(func.count())
            .select_from(User)
            .where(User.tenant_id == tenant_id, User.del_flag == DelFlag.EXISTS)
        )
        return await self._session.scalar(stmt) or 0

    async def add(self, user: User) -> None:
        """写进当前事务，不提交。

        flush 是必须的：唯一索引冲突要在这里就抛出来给用例处理，而且自增 id 得取回来才能
        返回给调用方。
        """
        self._session.add(user)
        await self._session.flush()
