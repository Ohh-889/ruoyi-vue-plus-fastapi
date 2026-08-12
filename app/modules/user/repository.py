"""用户表的持久化。

软删除条件没有全局过滤器，每条查询都要自己带上，所以语句只收敛在这个文件里。

租户条件本来是自动补的，这里仍然显式写着并且从参数传进来：认证要先按租户查到人，才谈得上
"当前租户是谁"，这些语句跑的时候调用链上还没有租户上下文。重复的条件不影响结果。
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence

from sqlalchemy import ColumnElement, Row, Select, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped

from app.core.pagination import PageResult, PageWindow
from app.infra.db.data_scope import DataScopeColumns, apply_data_scope
from app.infra.db.mixins import DelFlag
from app.infra.db.pagination import paginate_scalars
from app.infra.db.sorting import apply_sort
from app.modules.user.listing import UserListFilter
from app.modules.user.models import User, UserPost, UserRole
from app.shared.enums import Status

# 对应 RuoYi `SysUserMapper` 上的 `@DataPermission({deptName → dept_id, userName → create_by})`。
# "仅本人"认的是建号的人而不是这一行是谁：RuoYi 用的就是 create_by，自己建的账号自己管。
_DATA_SCOPE = DataScopeColumns(dept=User.dept_id, user=User.create_by)

_SORT_COLUMNS = {
    "userId": User.id,
    "deptId": User.dept_id,
    "userName": User.username,
    "nickName": User.nickname,
    "email": User.email,
    "phonenumber": User.phonenumber,
    "sex": User.sex,
    "status": User.status,
    "loginDate": User.login_date,
    "createTime": User.created_at,
}


def _users_with_role(role_id: int) -> Select[tuple[int]]:
    """挂着这个角色的人。给上面两条筛选当子查询用。"""
    return select(UserRole.user_id).where(UserRole.role_id == role_id)


def _group(rows: Iterable[Row[tuple[int, int]]]) -> dict[int, list[int]]:
    """把 (user_id, 关联 id) 的行按人归拢。"""
    grouped: dict[int, list[int]] = {}
    for user_id, related_id in rows:
        grouped.setdefault(user_id, []).append(related_id)
    return grouped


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

        最多命中一行：(tenant_id, email) 上有唯一索引，而软删除会把邮箱一起归档，占着索引的
        那些行匹配不上真实地址。

        传进来的地址必须是规范化过的（`core/emailaddr.py`），落库的也是规范化之后的值。
        两边有一边漏了就查不到，PostgreSQL 上尤其明显。
        """
        stmt = select(User).where(
            User.tenant_id == tenant_id,
            User.email == email,
            User.del_flag == DelFlag.EXISTS,
        )
        return await self._session.scalar(stmt)

    async def find_by_phone(self, tenant_id: str, phone: str) -> User | None:
        """手机验证码登录用，按租户内的手机号取整行，找不到返回 None。

        手机号列上没有唯一约束（RuoYi 的表结构就没有），同一个号码可能有多行，取第一行，
        代价是撞号码时登进哪个账号不确定。邮箱那条路已经用唯一索引堵上了，这条还没有。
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

        不带 tenant_id 参数：登录和续签走到这里时调用链上还没有租户上下文，按主键点查本来就
        够——id 是全局唯一的，而且它是上一步按租户查出来的。登录之后的管理接口走到这里时
        scoping 会补一个租户条件，账号改不了租户（`infra/db/scoping.py` 的 CrossTenantWrite
        拦着），所以那个条件恒真，不会把人查丢。
        """
        stmt = select(User).where(User.id == user_id, User.del_flag == DelFlag.EXISTS)
        return await self._session.scalar(stmt)

    async def find_by_ids(self, user_ids: Collection[int]) -> list[User]:
        """按一串 id 取整行。停用的也取，批量删除要靠它算出哪些 id 根本不存在。"""
        if not user_ids:
            return []
        stmt = (
            select(User)
            .where(User.id.in_(user_ids), User.del_flag == DelFlag.EXISTS)
            .order_by(User.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def find_selectable(
        self, user_ids: Collection[int] | None, dept_id: int | None
    ) -> list[User]:
        """下拉框要的用户：只回没停用的。两个条件都不给就是本租户全部。

        `user_ids` 给 None 表示不限定 id，和 RuoYi 的 `selectUserByIds(null, deptId)` 一致。
        """
        stmt = select(User).where(User.del_flag == DelFlag.EXISTS, User.status == Status.NORMAL)
        if user_ids is not None:
            stmt = stmt.where(User.id.in_(user_ids))
        if dept_id is not None:
            stmt = stmt.where(User.dept_id == dept_id)
        return list((await self._session.scalars(stmt.order_by(User.id))).all())

    async def find_by_dept(self, dept_id: int) -> list[User]:
        """这个部门下的用户。停用的也回：这是部门详情页在用，看得见才知道人还在。"""
        stmt = (
            select(User)
            .where(User.dept_id == dept_id, User.del_flag == DelFlag.EXISTS)
            .order_by(User.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def find_role_ids(self, user_id: int) -> list[int]:
        """这个人挂着哪些角色。角色停没停用不在这里判，那是 role 上下文的规则。"""
        stmt = select(UserRole.role_id).where(UserRole.user_id == user_id)
        return list((await self._session.scalars(stmt)).all())

    async def find_post_ids(self, user_id: int) -> list[int]:
        """这个人挂着哪些岗位。岗位停没停用不在这里判，那是 post 上下文的规则。"""
        stmt = select(UserPost.post_id).where(UserPost.user_id == user_id)
        return list((await self._session.scalars(stmt)).all())

    async def find_role_ids_of(self, user_ids: Collection[int]) -> dict[int, list[int]]:
        """一批人各自挂着哪些角色。没有关联的人不出现在结果里。"""
        if not user_ids:
            return {}
        stmt = (
            select(UserRole.user_id, UserRole.role_id)
            .where(UserRole.user_id.in_(user_ids))
            .order_by(UserRole.user_id, UserRole.role_id)
        )
        return _group((await self._session.execute(stmt)).all())

    async def find_post_ids_of(self, user_ids: Collection[int]) -> dict[int, list[int]]:
        """一批人各自挂着哪些岗位。没有关联的人不出现在结果里。"""
        if not user_ids:
            return {}
        stmt = (
            select(UserPost.user_id, UserPost.post_id)
            .where(UserPost.user_id.in_(user_ids))
            .order_by(UserPost.user_id, UserPost.post_id)
        )
        return _group((await self._session.execute(stmt)).all())

    async def replace_role_bindings(self, user_id: int, role_ids: Collection[int]) -> None:
        """把这个人的角色整体换成给定的这批，不提交。

        整体覆盖而不是增量：表单提交的是勾选后的完整状态，按增量处理的话取消勾选的那些永远
        摘不掉。
        """
        await self._session.execute(delete(UserRole).where(UserRole.user_id == user_id))
        if role_ids:
            self._session.add_all(
                UserRole(user_id=user_id, role_id=role_id) for role_id in sorted(set(role_ids))
            )
        await self._session.flush()

    async def replace_post_bindings(self, user_id: int, post_ids: Collection[int]) -> None:
        """把这个人的岗位整体换成给定的这批，不提交。理由同 `replace_role_bindings`。"""
        await self._session.execute(delete(UserPost).where(UserPost.user_id == user_id))
        if post_ids:
            self._session.add_all(
                UserPost(user_id=user_id, post_id=post_id) for post_id in sorted(set(post_ids))
            )
        await self._session.flush()

    async def delete_bindings_of(self, user_ids: Collection[int]) -> None:
        """删账号时把他们的角色和岗位关联一起清掉，不提交。

        用户是软删除，这两张关联表却是真删：留着的话，"挂着 3 号角色的人数"会把已经注销的
        账号数进去，角色因此永远删不掉。
        """
        if not user_ids:
            return
        await self._session.execute(delete(UserRole).where(UserRole.user_id.in_(user_ids)))
        await self._session.execute(delete(UserPost).where(UserPost.user_id.in_(user_ids)))

    async def count_with_role(self, role_id: int) -> int:
        """挂着这个角色的人数。角色模块停用、删除角色前要问它。

        只看 sys_user_role 有没有行，不联用户表：删账号的用例会把这个人的角色关联一起删掉，
        留在表里的行就是还生效的关联。
        """
        stmt = select(func.count()).select_from(UserRole).where(UserRole.role_id == role_id)
        return await self._session.scalar(stmt) or 0

    async def find_users_with_role(self, role_id: int, user_ids: Collection[int]) -> set[int]:
        """这批人里已经挂着这个角色的那几个。批量授权前用它去重。"""
        if not user_ids:
            return set()
        stmt = select(UserRole.user_id).where(
            UserRole.role_id == role_id, UserRole.user_id.in_(user_ids)
        )
        return set((await self._session.scalars(stmt)).all())

    async def add_role_bindings(self, role_id: int, user_ids: Collection[int]) -> None:
        """把这批人挂到角色上，不提交。已经挂着的要先由调用方剔掉，主键会拦但那是 500。"""
        if not user_ids:
            return
        self._session.add_all(
            UserRole(user_id=user_id, role_id=role_id) for user_id in sorted(set(user_ids))
        )
        await self._session.flush()

    async def remove_role_bindings(self, role_id: int, user_ids: Collection[int]) -> None:
        """解除这批人和这个角色的绑定，不提交。"""
        if not user_ids:
            return
        await self._session.execute(
            delete(UserRole).where(UserRole.role_id == role_id, UserRole.user_id.in_(user_ids))
        )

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

    async def exists_username(self, username: str, *, exclude_id: int | None) -> bool:
        """本租户内有没有别人用着这个账号名。改自己的时候要把自己排除掉。

        和 `exists_by_username` 分开：那个带 tenant_id 参数，给注册用（那时还没有租户上下
        文）；这个是登录之后的管理接口，租户条件由 scoping 自动补。
        """
        return await self._exists(User.username == username, exclude_id=exclude_id)

    async def exists_phone(self, phone: str, *, exclude_id: int | None) -> bool:
        """本租户内有没有别人用着这个手机号。"""
        return await self._exists(User.phonenumber == phone, exclude_id=exclude_id)

    async def exists_email(self, email: str, *, exclude_id: int | None) -> bool:
        """本租户内有没有别人用着这个邮箱。"""
        return await self._exists(User.email == email, exclude_id=exclude_id)

    async def _exists(self, condition: ColumnElement[bool], *, exclude_id: int | None) -> bool:
        stmt = select(User.id).where(condition, User.del_flag == DelFlag.EXISTS).limit(1)
        if exclude_id is not None:
            stmt = stmt.where(User.id != exclude_id)
        return await self._session.scalar(stmt) is not None

    async def find_id_by_username(self, username: str) -> int | None:
        """按账号名取用户 id，没有这个人返回 None。

        不带 tenant_id 参数：调用它的是登录之后的管理接口，那时租户条件由 scoping 自动补。
        """
        stmt = select(User.id).where(User.username == username, User.del_flag == DelFlag.EXISTS)
        return await self._session.scalar(stmt)

    async def find_ids_by_usernames(self, usernames: Collection[str]) -> dict[str, int]:
        """这批账号名各自对应的用户 id，库里没有的不出现在结果里。

        导入一次几千行，一行一条 `find_id_by_username` 就是几千次往返。
        """
        if not usernames:
            return {}
        stmt = select(User.username, User.id).where(
            User.username.in_(usernames), User.del_flag == DelFlag.EXISTS
        )
        return {username: user_id for username, user_id in await self._session.execute(stmt)}

    async def owners_by_email(self, emails: Collection[str]) -> dict[str, int]:
        """这批邮箱各自被谁占着，没人用的不出现在结果里。"""
        return await self._owners(User.email, emails)

    async def owners_by_phone(self, phones: Collection[str]) -> dict[str, int]:
        """这批手机号各自被谁占着。"""
        return await self._owners(User.phonenumber, phones)

    async def _owners(self, column: Mapped[str | None], values: Collection[str]) -> dict[str, int]:
        """回的是"谁占着"而不是"占没占"：覆盖已有账号时，值本来就是他自己的不算冲突。"""
        if not values:
            return {}
        stmt = select(column, User.id).where(column.in_(values), User.del_flag == DelFlag.EXISTS)
        return {value: user_id for value, user_id in await self._session.execute(stmt)}

    async def add_all(self, users: Sequence[User]) -> None:
        """整批插入。调用方负责提交，也负责接住唯一索引冲突。"""
        self._session.add_all(users)
        await self._session.flush()

    async def find_usernames(self, user_ids: Collection[int]) -> dict[int, str]:
        """这批用户 id 各自的账号名，查不到的不出现在结果里。

        不带 del_flag 条件：调用方拿它显示历史数据的操作人，账号注销之后那些数据仍然要说得清
        是谁建的。
        """
        if not user_ids:
            return {}
        stmt = select(User.id, User.username).where(User.id.in_(user_ids))
        return {user_id: username for user_id, username in (await self._session.execute(stmt))}

    async def find_nicknames(self, user_ids: Collection[int]) -> dict[int, str]:
        """这批用户 id 各自的昵称，查不到的不出现在结果里。

        和 `find_usernames` 一样不带 del_flag 条件：调用方拿它显示"部门负责人是谁"，人离职
        之后那个部门仍然要说得清挂的是谁。
        """
        if not user_ids:
            return {}
        stmt = select(User.id, User.nickname).where(User.id.in_(user_ids))
        return {user_id: nickname for user_id, nickname in (await self._session.execute(stmt))}

    async def exists_in_dept(self, dept_id: int) -> bool:
        """这个部门下还有没有没删的账号。部门模块停用、删除部门前要问它。"""
        stmt = (
            select(User.id).where(User.dept_id == dept_id, User.del_flag == DelFlag.EXISTS).limit(1)
        )
        return await self._session.scalar(stmt) is not None

    async def find_assigned_post_ids(self, post_ids: Collection[int]) -> set[int]:
        """这些岗位里还有人挂着的那几个。

        只看 sys_user_post 有没有行，不联用户表：删账号的用例会把这个人的岗位关联一起删掉，
        留在表里的行就是还生效的关联。
        """
        if not post_ids:
            return set()
        stmt = select(UserPost.post_id).where(UserPost.post_id.in_(post_ids)).distinct()
        return set((await self._session.scalars(stmt)).all())

    async def count_by_tenant(self, tenant_id: str) -> int:
        """租户下还活着的用户数。租户人数上限按这个数算，删掉的账号要腾出名额。"""
        stmt = (
            select(func.count())
            .select_from(User)
            .where(User.tenant_id == tenant_id, User.del_flag == DelFlag.EXISTS)
        )
        return await self._session.scalar(stmt) or 0

    async def page(
        self,
        criteria: UserListFilter,
        window: PageWindow,
        *,
        dept_ids: Collection[int] | None = None,
    ) -> PageResult[User]:
        """按管理端条件分页查询当前租户的未删除用户。"""
        if dept_ids is not None and not dept_ids:
            return PageResult(records=[], total=0)

        stmt = select(User).where(User.del_flag == DelFlag.EXISTS)
        if criteria.user_id is not None:
            stmt = stmt.where(User.id == criteria.user_id)
        if criteria.user_ids:
            stmt = stmt.where(User.id.in_(criteria.user_ids))
        if criteria.exclude_user_ids:
            stmt = stmt.where(User.id.not_in(criteria.exclude_user_ids))
        if criteria.in_role is not None:
            stmt = stmt.where(User.id.in_(_users_with_role(criteria.in_role)))
        if criteria.not_in_role is not None:
            stmt = stmt.where(User.id.not_in(_users_with_role(criteria.not_in_role)))
        if criteria.username:
            stmt = stmt.where(User.username.contains(criteria.username, autoescape=True))
        if criteria.nickname:
            stmt = stmt.where(User.nickname.contains(criteria.nickname, autoescape=True))
        if criteria.phone:
            stmt = stmt.where(User.phonenumber.contains(criteria.phone, autoescape=True))
        if criteria.status is not None:
            stmt = stmt.where(User.status == criteria.status)
        if criteria.created_from is not None:
            stmt = stmt.where(User.created_at >= criteria.created_from)
        if criteria.created_to is not None:
            stmt = stmt.where(User.created_at <= criteria.created_to)
        if dept_ids is not None:
            stmt = stmt.where(User.dept_id.in_(dept_ids))

        # 没给排序时按主键，和 RuoYi 用户列表一致。
        stmt = apply_sort(stmt, criteria.sort, columns=_SORT_COLUMNS, tiebreak_field="userId")
        return await paginate_scalars(self._session, apply_data_scope(stmt, _DATA_SCOPE), window)

    async def count_visible(self, user_id: int) -> int:
        """按数据权限过滤之后还看不看得见这个账号，对应 RuoYi 的 `countUserById`。

        不存在和看不见都是 0，理由和部门那条一样：分开等于让人能拿它枚举别的账号。
        """
        stmt = (
            select(func.count())
            .select_from(User)
            .where(User.id == user_id, User.del_flag == DelFlag.EXISTS)
        )
        return await self._session.scalar(apply_data_scope(stmt, _DATA_SCOPE)) or 0

    async def add(self, user: User) -> None:
        """写进当前事务，不提交。

        flush 是必须的：唯一索引冲突要在这里就抛出来给用例处理，而且自增 id 得取回来才能
        返回给调用方。
        """
        self._session.add(user)
        await self._session.flush()
