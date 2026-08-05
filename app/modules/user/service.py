"""用户模块的用例入口。外部模块只调这里的方法，不碰 models.py 和 repository.py。

密码在这一层进出，明文和哈希都不往外走：repository 只认已经算好的哈希串，auth 模块从头到
尾看不到任何一种形式的密码，它拿到的是 `AuthenticatedUser`。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult
from app.core.security import dummy_verify, hash_password, verify_password
from app.modules.dept.service import DeptService
from app.modules.user.exceptions import (
    BadCredentials,
    EmailNotRegistered,
    NotSuperAdmin,
    PhoneNotRegistered,
    UsernameTaken,
    UserNotFound,
)
from app.modules.user.listing import UserListFilter, UserListItem
from app.modules.user.models import User
from app.modules.user.repository import UserRepository


@dataclass(frozen=True, slots=True)
class AuthenticatedUser:
    """已经验过身份的用户，是本模块给外部模块的契约。

    只有身份，没有密码哈希、没有状态字段。给出去的是实体的话，调用方迟早会自己读
    `user.password` 或者自己判 `status`，那两条规则就散到模块外面去了。
    """

    id: int
    tenant_id: str
    username: str
    nickname: str
    # 部门名，没有部门就是空串。拿到它的地方（会话、操作日志）只用来显示，各自再去查一次
    # 部门表就是同一份数据查三遍。
    dept_name: str = ""
    # 部门 id，没挂部门就是 None。审计列 create_dept 记的是它而不是名字：部门改名之后，
    # 旧数据仍然要指向同一个部门。
    dept_id: int | None = None


def _identity(user: User, dept_name: str = "") -> AuthenticatedUser:
    return AuthenticatedUser(
        id=user.id,
        tenant_id=user.tenant_id,
        username=user.username,
        nickname=user.nickname,
        dept_name=dept_name,
        dept_id=user.dept_id,
    )


class UserService:
    def __init__(
        self, session: AsyncSession, repository: UserRepository, depts: DeptService
    ) -> None:
        self._session = session
        self._repository = repository
        self._depts = depts

    async def verify_credentials(self, *, tenant_id: str, username: str, password: str) -> int:
        """校验账号密码，对得上返回用户 id，否则抛 `BadCredentials`。

        账号不存在和密码不对抛的是同一个异常，异常消息里也不写是哪一种。分开的话，调用方
        只要比对文案就能把库里有哪些账号名枚举出来。

        **账号能不能登不在这里判**，拿到 id 的调用方接着走 `get_active`。判在这里的话，
        "账号已停用"会落进调用方圈住这一步的那些计数里（比如连错锁定），被当成一次输错密码。
        顺序仍然是密码先验、状态后验：不知道密码的人试不出哪些账号被停用了。
        """
        user = await self._repository.find_by_username(tenant_id, username)
        if user is None:
            # 查无此人也真算一次哈希。不算的话"账号不存在"是一毫秒、"密码错了"是几百毫秒，
            # 掐表就能把注册过的账号筛出来。
            dummy_verify()
            raise BadCredentials(username)

        if not verify_password(password, user.password):
            raise BadCredentials(username)

        return user.id

    async def get_active_by_email(self, tenant_id: str, email: str) -> AuthenticatedUser:
        """邮箱登录用：拿邮箱换一个当前可用的用户。

        这一层不验邮箱验证码，调用方验过了才来。所以"没有这个邮箱"可以直说——能走到这里
        的人已经证明了自己收得到那个邮箱的信，告诉他没注册过不泄漏任何他不知道的事。
        """
        user = await self._repository.find_by_email(tenant_id, email)
        if user is None:
            raise EmailNotRegistered(email)

        user.ensure_can_login()
        return await self._with_dept(user)

    async def email_exists(self, tenant_id: str, email: str) -> bool:
        """租户内有没有用这个邮箱的账号。发验证码之前问一次，别给陌生地址发信。

        停用的账号也算存在：让他收到码、走到登录再被告知"账号已停用"，比在发码这一步
        沉默地什么都不发要好排查。
        """
        return await self._repository.find_by_email(tenant_id, email) is not None

    async def get_active_by_phone(self, tenant_id: str, phone: str) -> AuthenticatedUser:
        """手机验证码登录用：拿手机号换一个当前可用的用户。

        这一层不验短信验证码，调用方验过了才来。所以"没有这个号码"可以直说——能走到这里
        的人已经证明了自己收得到那个号码的短信。
        """
        user = await self._repository.find_by_phone(tenant_id, phone)
        if user is None:
            raise PhoneNotRegistered(phone)

        user.ensure_can_login()
        return await self._with_dept(user)

    async def phone_exists(self, tenant_id: str, phone: str) -> bool:
        """租户内有没有用这个手机号的账号。发验证码之前问一次，别给陌生号码发短信。

        停用的账号也算存在：让他收到码、走到登录再被告知"账号已停用"，比在发码这一步
        沉默地什么都不发要好排查。
        """
        return await self._repository.find_by_phone(tenant_id, phone) is not None

    async def get_active(self, user_id: int) -> AuthenticatedUser:
        """按 id 取一个当前可用的用户。

        密码登录验完密码接着走这里，续签令牌也走这里。停用和删号是靠这一步生效的：会话记录
        躺在 redis 里不会自己失效，重新查一遍库，被停掉的账号最多再撑一个访问令牌的有效期。
        """
        user = await self._repository.find_by_id(user_id)
        if user is None:
            raise UserNotFound(user_id)

        user.ensure_can_login()
        return await self._with_dept(user)

    async def ensure_super_admin(self, user_id: int) -> None:
        """不是超管就抛。管理会话这类还没有权限点可挂的接口暂时靠它挡。

        这是个**过渡措施**，角色模块落地后换成权限校验：它表达不了"运维角色也能强退"，
        只能是"除了 1 号账号谁都不行"。粗，但不会放错人。
        """
        user = await self._repository.find_by_id(user_id)
        if user is None:
            raise UserNotFound(user_id)
        if not user.is_super_admin:
            raise NotSuperAdmin(user_id)

    async def is_super_admin(self, user_id: int) -> bool:
        """是不是超管，账号已经不在了也算不是。

        和 `ensure_super_admin` 分成两个方法：那个是门禁，进不去就抛；这个是给"超管能多看到
        一些东西"用的，那种地方不该靠 try/except 走正常分支。判定同样只看 id，同样是角色
        模块落地前的过渡。
        """
        user = await self._repository.find_by_id(user_id)
        return user is not None and user.is_super_admin

    async def role_ids_of(self, user_id: int) -> list[int]:
        """这个人挂着哪些角色。role 模块拿它去查授权，本模块不判角色的状态。"""
        return await self._repository.find_role_ids(user_id)

    async def _with_dept(self, user: User) -> AuthenticatedUser:
        """补上部门名。多一次主键点查，只发生在登录和续签这两条路上。"""
        return _identity(user, await self._depts.name_of(user.dept_id))

    async def record_login(self, user_id: int, ip: str | None) -> None:
        """登录成功后记一次最后登录信息，自成一个事务。"""
        await self._repository.touch_login(user_id, ip)
        await self._session.commit()

    async def count_in_tenant(self, tenant_id: str) -> int:
        """租户下的用户数。租户模块判人数上限要用它，那边不查用户表。"""
        return await self._repository.count_by_tenant(tenant_id)

    async def list_users(self, criteria: UserListFilter) -> PageResult[UserListItem]:
        """分页查询当前租户的用户，并批量补齐部门名。"""
        dept_ids = None
        if criteria.dept_id is not None:
            dept_ids = await self._depts.subtree_ids(criteria.dept_id)

        page = await self._repository.page(criteria, dept_ids=dept_ids)
        names = await self._depts.names_of(
            {user.dept_id for user in page.records if user.dept_id is not None}
        )
        return PageResult(
            records=[
                UserListItem(
                    id=user.id,
                    tenant_id=user.tenant_id,
                    dept_id=user.dept_id,
                    username=user.username,
                    nickname=user.nickname,
                    user_type=user.user_type,
                    email=user.email,
                    phone=user.phonenumber,
                    sex=user.sex,
                    avatar=user.avatar,
                    status=user.status,
                    login_ip=user.login_ip,
                    login_date=user.login_date,
                    remark=user.remark,
                    created_at=user.created_at,
                    dept_name=names.get(user.dept_id, "") if user.dept_id is not None else "",
                )
                for user in page.records
            ],
            total=page.total,
        )

    async def create(self, *, tenant_id: str, username: str, password: str) -> int:
        """建一个用户，返回落库后的用户 id。

        一次调用一个事务，就一条 INSERT。提交放在这里而不是接口层：会话依赖不替谁提交，
        谁划事务边界谁负责。

        昵称先跟账号名一致，注册表单没有这一项。用户进系统后自己改。
        """
        if await self._repository.exists_by_username(tenant_id, username):
            raise UsernameTaken(username)

        user = User(
            tenant_id=tenant_id,
            username=username,
            nickname=username,
            password=hash_password(password),
        )
        try:
            await self._repository.add(user)
        except IntegrityError as exc:
            # 查重和插入之间有窗口，同名的两个请求会一起通过上面那道检查。唯一索引是真正
            # 的裁判，撞上了按"账号名被占用"处理，不能让它变成 500。
            await self._session.rollback()
            raise UsernameTaken(username) from exc

        await self._session.commit()
        return user.id
