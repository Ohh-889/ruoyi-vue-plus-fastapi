"""用户模块的用例入口。外部模块只调这里的方法，不碰 models.py 和 repository.py。

密码在这一层进出，明文和哈希都不往外走：repository 只认已经算好的哈希串，auth 模块从头到
尾看不到任何一种形式的密码，它拿到的是 `AuthenticatedUser`。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Collection, Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.excel import RowError
from app.core.exceptions import public_message_for, resolve_error_mapping
from app.core.pagination import PageResult, PageWindow, iter_pages
from app.core.security import dummy_verify, hash_password, verify_password
from app.modules.config.constants import INIT_PASSWORD_KEY
from app.modules.config.service import ConfigService
from app.modules.dept.service import DeptService
from app.modules.tenant.service import TenantService
from app.modules.user.constants import (
    AVATAR_EXTENSIONS,
    EXPORT_PAGE_SIZE,
    SUPER_ADMIN_ID,
    Sex,
)
from app.modules.user.exceptions import (
    AvatarTypeRejected,
    BadCredentials,
    EmailNotRegistered,
    EmailTaken,
    NotSuperAdmin,
    OldPasswordMismatch,
    PasswordUnchanged,
    PhoneNotRegistered,
    PhoneTaken,
    SelfDeletionRejected,
    SessionUserGone,
    SuperAdminUserProtected,
    UnknownPostAssigned,
    UserDataScopeDenied,
    UserError,
    UsernameTaken,
    UserNotFound,
)
from app.modules.user.listing import UserListFilter, UserListItem
from app.modules.user.models import User
from app.modules.user.ports import (
    AvatarStore,
    AvatarUpload,
    PostCatalog,
    RoleCatalog,
    StoredAvatar,
)
from app.modules.user.repository import UserRepository
from app.shared.enums import Status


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


@dataclass(frozen=True, slots=True)
class UserDetail:
    """管理端用户详情：本人那一行，加上他挂着的角色和岗位。"""

    user: UserListItem
    role_ids: list[int]
    post_ids: list[int]


@dataclass(frozen=True, slots=True)
class UserBindings:
    """一个人挂着的角色和岗位，只有 id。名字要各自去问 role 和 post 模块。"""

    role_ids: list[int]
    post_ids: list[int]


@dataclass(frozen=True, slots=True)
class UserDraft:
    """建号和改号共用的入参。默认值和建表时的默认值一致。

    `password` 只有新增用得上；改号那条路不带密码，重置密码是单独一条接口。
    """

    username: str
    nickname: str
    password: str | None = None
    dept_id: int | None = None
    email: str | None = None
    phone: str | None = None
    sex: Sex = Sex.UNKNOWN
    status: Status = Status.NORMAL
    remark: str | None = None
    role_ids: tuple[int, ...] = ()
    post_ids: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class ProfileDraft:
    """当事人在个人中心能改的那几项。

    比 `UserDraft` 少的都是他不该自己动的：账号名、状态、部门、角色、岗位。少收一个字段就少
    一条越权路径，所以这里不是把 `UserDraft` 拿来复用再忽略几项。
    """

    nickname: str
    email: str | None = None
    phone: str | None = None
    sex: Sex = Sex.UNKNOWN


@dataclass(frozen=True, slots=True)
class UserImport:
    """导入文件里的一行：行号加上已经转好的建号入参。

    行号一路带到结果里。用户拿到"账号名已被占用"却不知道是哪一行的话，一万行的文件里
    根本找不回来。
    """

    number: int
    draft: UserDraft


@dataclass(frozen=True, slots=True)
class ImportFailure:
    """一行没能导进去。"""

    number: int
    message: str


@dataclass(frozen=True, slots=True)
class ImportTally:
    """导入的累计结果。逐批合并，最后一次性回给调用方。"""

    created: int = 0
    updated: int = 0
    failures: tuple[ImportFailure, ...] = ()

    @property
    def total(self) -> int:
        return self.created + self.updated + len(self.failures)

    def merge(self, other: ImportTally) -> ImportTally:
        return ImportTally(
            created=self.created + other.created,
            updated=self.updated + other.updated,
            failures=self.failures + other.failures,
        )

    @classmethod
    def of_parse_errors(cls, errors: Iterable[RowError]) -> ImportTally:
        """把解析阶段的行内错误折进来，和落库失败的行汇成同一份明细。"""
        return cls(failures=tuple(ImportFailure(error.number, error.message) for error in errors))


def _item(user: User, dept_name: str) -> UserListItem:
    return UserListItem(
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
        dept_name=dept_name,
    )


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
            raise SessionUserGone(user_id)

        user.ensure_can_login()
        return await self._with_dept(user)

    async def ensure_super_admin(self, user_id: int) -> None:
        """不是超管就抛。租户管理那几条在权限点之外还要卡这个身份，用的就是它。

        只认 `id == 1`，表达不了"运维角色也算平台方"。真要放开得先有平台管理员这个概念，
        不是在这里加判断。
        """
        user = await self._repository.find_by_id(user_id)
        if user is None:
            raise SessionUserGone(user_id)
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

    async def bindings_of(self, user_ids: Collection[int]) -> dict[int, UserBindings]:
        """一批人各自挂着的角色和岗位。两条查询，不随人数增长。

        一个关联都没有的人也给一条空的：调用方拿到的是"查过了，没有"，不用自己补默认值。
        """
        roles = await self._repository.find_role_ids_of(user_ids)
        posts = await self._repository.find_post_ids_of(user_ids)
        return {
            user_id: UserBindings(role_ids=roles.get(user_id, []), post_ids=posts.get(user_id, []))
            for user_id in user_ids
        }

    async def count_with_role(self, role_id: int) -> int:
        """挂着这个角色的人数。角色模块停用、删除角色前要问它，那边不查 `sys_user_role`。"""
        return await self._repository.count_with_role(role_id)

    async def assign_role(self, role_id: int, user_ids: Collection[int]) -> None:
        """把这批人挂到一个角色上，自成一个事务。已经挂着的跳过，重复授权不报错。

        RuoYi 直接批量插入，前端把已授权的人再勾一次就撞主键。那对操作者来说是"授权失败"，
        可他要的结果（这些人有这个角色）本来就已经成立了。
        """
        already = await self._repository.find_users_with_role(role_id, user_ids)
        await self._repository.add_role_bindings(
            role_id, [user_id for user_id in user_ids if user_id not in already]
        )
        await self._session.commit()

    async def unassign_role(self, role_id: int, user_ids: Collection[int]) -> None:
        """解除这批人和一个角色的绑定，自成一个事务。没挂着的静默跳过。"""
        await self._repository.remove_role_bindings(role_id, user_ids)
        await self._session.commit()

    async def assigned_post_ids(self, post_ids: Collection[int]) -> set[int]:
        """这些岗位里还有人挂着的那几个。岗位模块停用、删除岗位前要问它。

        `sys_user_post` 在本模块，岗位模块不直接查它。回的是 id 集合而不是人数：调用方只要
        知道"能不能动"，一批岗位问一次就够，不用逐个去数。
        """
        return await self._repository.find_assigned_post_ids(post_ids)

    async def id_of_username(self, username: str) -> int | None:
        """账号名对应的用户 id，没有这个人返回 None。按创建人筛列表的模块要用它。"""
        return await self._repository.find_id_by_username(username)

    async def usernames_of(self, user_ids: Collection[int]) -> dict[int, str]:
        """这批用户 id 各自的账号名，查不到的不出现在结果里。

        审计列上留的是用户 id，要显示成人名的模块问它，一页问一次，不逐行去查。
        """
        return await self._repository.find_usernames(user_ids)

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

    async def list_users(
        self, criteria: UserListFilter, window: PageWindow
    ) -> PageResult[UserListItem]:
        """分页查询当前租户的用户，并批量补齐部门名。"""
        dept_ids = None
        if criteria.dept_id is not None:
            dept_ids = await self._depts.subtree_ids(criteria.dept_id)

        page = await self._repository.page(criteria, window, dept_ids=dept_ids)
        return PageResult(records=await self._items(page.records), total=page.total)

    def iter_export_pages(
        self, criteria: UserListFilter, *, size: int = EXPORT_PAGE_SIZE
    ) -> AsyncIterator[list[UserListItem]]:
        """按页交出导出数据，整张表不同时进内存。"""
        return iter_pages(lambda window: self.list_users(criteria, window), size=size)

    async def list_selectable(
        self, *, user_ids: Collection[int] | None, dept_id: int | None
    ) -> list[UserListItem]:
        """用户下拉框。只回没停用的，两个条件都不给就是本租户全部。"""
        return await self._items(await self._repository.find_selectable(user_ids, dept_id))

    async def list_by_dept(self, dept_id: int) -> list[UserListItem]:
        """一个部门下的用户，只看这个部门本身，不含下级。"""
        return await self._items(await self._repository.find_by_dept(dept_id))

    async def get_profile(self, user_id: int) -> UserListItem:
        """按 id 取一个用户，没有这个人就抛 `UserNotFound`。

        **不过数据权限。** 调用方只能拿它查会话里那个 user_id，也就是查自己。查别人用下面
        那个。RuoYi 在同一个位置用 `DataPermissionHelper.ignore(...)` 圈出同一个口子。
        """
        user = await self._require(user_id)
        return _item(user, await self._depts.name_of(user.dept_id))

    async def get_managed_profile(self, user_id: int) -> UserListItem:
        """管理端按 id 取别人，过一道数据权限。授权角色那个界面用它。"""
        item = await self.get_profile(user_id)
        await _ensure_visible(self._repository, user_id)
        return item

    async def get_detail(self, user_id: int) -> UserDetail:
        """管理端用户详情，连他挂着的角色和岗位一起，没有这个人就抛 `UserNotFound`。"""
        user = await self._require(user_id)
        await _ensure_visible(self._repository, user_id)
        return UserDetail(
            user=_item(user, await self._depts.name_of(user.dept_id)),
            role_ids=await self._repository.find_role_ids(user_id),
            post_ids=await self._repository.find_post_ids(user_id),
        )

    async def post_ids_of(self, user_id: int) -> list[int]:
        """这个人挂着哪些岗位。`sys_user_post` 在本模块，岗位模块不直接查它。"""
        return await self._repository.find_post_ids(user_id)

    async def _require(self, user_id: int) -> User:
        user = await self._repository.find_by_id(user_id)
        if user is None:
            raise UserNotFound(user_id)
        return user

    async def _items(self, users: Sequence[User]) -> list[UserListItem]:
        """一批用户行补上部门名。部门名一次查完，不逐行去问。"""
        names = await self._depts.names_of(
            {user.dept_id for user in users if user.dept_id is not None}
        )
        return [
            _item(user, names.get(user.dept_id, "") if user.dept_id is not None else "")
            for user in users
        ]

    async def register(self, *, tenant_id: str, username: str, password: str) -> int:
        """注册一个用户，返回落库后的用户 id。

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


class UserProfileService:
    """个人中心：当事人改自己的资料、密码和头像。一次调用一个事务。

    没有跟 `UserAdminService` 合在一起，不只是为了少几个依赖。那边每条写路径都先过
    `_require_editable`，超管账号一律拦掉，而超管本人当然要能改自己的昵称和密码。合起来就得
    在每个方法上开一个"是本人就放行"的口子，漏开一次就是一条越权。

    用户 id 一律由调用方从会话里取，方法签名收的是它。这一层不认"请求体里的 userId"。
    """

    def __init__(
        self,
        session: AsyncSession,
        repository: UserRepository,
        depts: DeptService,
        avatars: AvatarStore,
    ) -> None:
        self._session = session
        self._repository = repository
        self._depts = depts
        self._avatars = avatars

    async def update(self, user_id: int, draft: ProfileDraft) -> UserListItem:
        """改自己的昵称、邮箱、手机号、性别。"""
        user = await self._require(user_id)
        await self._ensure_unique(draft, user_id=user_id)

        user.nickname = draft.nickname
        user.email = draft.email
        user.phonenumber = draft.phone
        user.sex = draft.sex
        await self._session.commit()
        return _item(user, await self._depts.name_of(user.dept_id))

    async def change_password(self, user_id: int, *, old_password: str, new_password: str) -> None:
        """改自己的密码，旧密码要对得上。明文只到这一层，落库的是哈希。

        从没设过密码的账号（`password` 存的是空串那个哨兵值）在这里一律对不上，只能找管理员
        重置。放行的话，谁先拿一个空的旧密码打过来，谁就把那个账号占为己有了。
        """
        user = await self._require(user_id)
        if not verify_password(old_password, user.password):
            raise OldPasswordMismatch(user_id)
        if verify_password(new_password, user.password):
            raise PasswordUnchanged(user_id)

        user.password = hash_password(new_password)
        await self._session.commit()

    async def change_avatar(self, user_id: int, upload: AvatarUpload) -> StoredAvatar:
        """换掉自己的头像，返回新头像的文件 id 和访问地址。

        先判格式再往桶里传：反过来的话，一个改了名的可执行文件会先在桶里落下来，然后才被拒。

        库里存的是文件记录的 id，不是那条 URL。私有桶的外链是每次现签的，存下来的那条几分钟
        后就再也打不开。

        存文件那一步自己提交，所以整条路不是一个事务：断在中间的结果是一条没人引用的文件
        记录，头像还是旧的。旧头像的文件也不删（RuoYi 一样），换一次就多一个。
        """
        user = await self._require(user_id)
        _, dot, extension = upload.original_name.rpartition(".")
        if not dot or extension.lower() not in AVATAR_EXTENSIONS:
            raise AvatarTypeRejected(upload.original_name)

        stored = await self._avatars.save(upload)
        user.avatar = stored.id
        await self._session.commit()
        return stored

    async def _require(self, user_id: int) -> User:
        user = await self._repository.find_by_id(user_id)
        if user is None:
            # 这里找不到的是发请求的人自己，令牌发出去之后账号被删了。抛 `UserNotFound` 的话
            # 他收到的是 404"用户不存在"，而实际该发生的是被登出。
            raise SessionUserGone(user_id)
        return user

    async def _ensure_unique(self, draft: ProfileDraft, *, user_id: int) -> None:
        """手机号和邮箱只在填了的时候查：没填的存 NULL，两行 NULL 在唯一性上不算冲突。"""
        if draft.phone and await self._repository.exists_phone(draft.phone, exclude_id=user_id):
            raise PhoneTaken(draft.phone)
        if draft.email and await self._repository.exists_email(draft.email, exclude_id=user_id):
            raise EmailTaken(draft.email)


class UserAdminService:
    """用户管理的增删改和角色授权。一次调用一个事务。

    和 `UserService` 分开的理由和 role、dept 那边一样：查询这一路被 auth、role、post、menu
    依赖着，写这一路要问角色和岗位模块"勾中的这些还在不在"。两件事塞进同一个类，那几个模块的
    对象图会连带拖上一堆写侧的依赖，而且成环。

    角色和岗位走 `ports.AssignableCatalog`，不直接 import 对方的 service，理由见 `ports.py`。
    """

    def __init__(
        self,
        session: AsyncSession,
        repository: UserRepository,
        depts: DeptService,
        tenants: TenantService,
        roles: RoleCatalog,
        posts: PostCatalog,
        configs: ConfigService,
        *,
        import_password_default: str,
    ) -> None:
        self._session = session
        self._repository = repository
        self._depts = depts
        self._tenants = tenants
        self._roles = roles
        self._posts = posts
        # 导入时给新账号设的初始密码，按租户配在参数表里，空串表示不设
        self._configs = configs
        # 参数表里没有 sys.user.initPassword 时用的兜底，取自 USER_IMPORT_DEFAULT_PASSWORD。
        # 配置从构造参数进来，用例不读全局 settings。
        self._import_password_default = import_password_default
        self._import_password_hashed: str | None = None

    async def create(self, tenant_id: str, draft: UserDraft) -> UserListItem:
        """管理端建一个用户。

        租户人数上限在这里判，和注册那条路走的是同一个用例入口。人数由本模块数好传过去：
        用户表属于本上下文，tenant 模块不查它。
        """
        # 没给密码时存空串这个哨兵值，不是 hash_password("")：后者是一个合法的哈希，谁都能拿
        # 一个空密码登进这个账号。空串在 verify_password 那边一律不匹配。
        return await self._create(
            tenant_id, draft, hash_password(draft.password) if draft.password else ""
        )

    async def _create(self, tenant_id: str, draft: UserDraft, password: str) -> UserListItem:
        """建号的正体，收的是算好的哈希。

        密码单独走一个参数而不是从 draft 里取，是为了让导入能把算好的哈希传进来：bcrypt 一次
        176ms，一批 500 行各算一次就是 88 秒。
        """
        used = await self._repository.count_by_tenant(tenant_id)
        await self._tenants.ensure_can_accept_new_user(tenant_id, used)
        await self._ensure_unique(draft, user_id=None)
        await self._ensure_dept_exists(draft.dept_id)
        await self._roles.ensure_assignable_to(draft.role_ids, user_id=None)
        post_ids = await self._checked_post_ids(draft.post_ids)

        # 密码在这一层进出：repository 只认已经算好的哈希串，明文不往下走
        user = _new_user(tenant_id, draft, password)
        try:
            await self._repository.add(user)
        except IntegrityError as exc:
            # 查重和插入之间有窗口，同名的两个请求会一起通过上面那道检查。唯一索引是真正
            # 的裁判，撞上了按"账号名被占用"处理，不能让它变成 500。
            await self._session.rollback()
            raise UsernameTaken(draft.username) from exc

        await self._repository.replace_role_bindings(user.id, draft.role_ids)
        await self._repository.replace_post_bindings(user.id, post_ids)
        await self._session.commit()
        # 回读一次才有 created_at：它是数据库的 CURRENT_TIMESTAMP，MySQL 又不支持
        # INSERT ... RETURNING，写完这一列在实例上仍是空的。不显式取，读它的时候会触发一次
        # 惰性加载，异步下直接抛 MissingGreenlet —— 而那时行已经提交了，客户端看到 500 但
        # 账号其实建成功了。
        await self._session.refresh(user)
        return _item(user, await self._depts.name_of(user.dept_id))

    async def update(self, user_id: int, draft: UserDraft) -> UserListItem:
        """改一个用户。角色和岗位整体覆盖，提交的是勾选后的完整状态。"""
        user = await self._require_editable(user_id)
        await self._ensure_unique(draft, user_id=user_id)
        await self._ensure_dept_exists(draft.dept_id)
        await self._roles.ensure_assignable_to(draft.role_ids, user_id=user_id)
        post_ids = await self._checked_post_ids(draft.post_ids)

        _apply(user, draft)
        await self._repository.replace_role_bindings(user_id, draft.role_ids)
        await self._repository.replace_post_bindings(user_id, post_ids)
        await self._session.commit()
        return _item(user, await self._depts.name_of(user.dept_id))

    async def import_users(
        self, tenant_id: str, rows: Sequence[UserImport], *, update_support: bool
    ) -> ImportTally:
        """整批导入：一次查重、一次插入、一次提交。

        逐行走 `create()` 的话每行要 7 条 SQL 加一次提交，一万行就是七万条。这里把查重合成
        三条 IN 查询，把新增合成一次 add_all，跑完整批只提交一次。

        校验不合格的行只是被挑出来记一条失败，不影响其余行落库。真撞上唯一索引（查重和插入
        之间有别的请求插了同名账号）才整批回滚，然后逐行重放一遍——整批插入报不出是哪一行
        冲突的，而失败明细必须带行号才有用。

        `update_support` 决定账号名已存在时是覆盖还是记一条失败，对应导入界面上那个
        "是否更新已存在的用户数据"的勾选框。新建的账号统一用配置里的初始密码，覆盖已有账号
        时不动人家的密码。
        """
        if not rows:
            return ImportTally()
        if any(row.draft.role_ids or row.draft.post_ids for row in rows):
            # 导入的行不带角色和岗位。真带了就走逐行那条路，它会把绑定一起写好。
            return await self._import_row_by_row(tenant_id, rows, update_support)

        try:
            return await self._import_batch(tenant_id, rows, update_support)
        except IntegrityError:
            await self._session.rollback()
            return await self._import_row_by_row(tenant_id, rows, update_support)

    async def _import_batch(
        self, tenant_id: str, rows: Sequence[UserImport], update_support: bool
    ) -> ImportTally:
        taken_ids = await self._repository.find_ids_by_usernames(
            [row.draft.username for row in rows]
        )
        emails = _UniqueColumn(
            await self._repository.owners_by_email({d.email for d in _drafts(rows) if d.email})
        )
        phones = _UniqueColumn(
            await self._repository.owners_by_phone({d.phone for d in _drafts(rows) if d.phone})
        )
        used = await self._repository.count_by_tenant(tenant_id)
        password = await self._import_password_hash()

        claimed_names: set[str] = set()
        failures: list[ImportFailure] = []
        creating: list[User] = []
        updating: list[tuple[int, UserDraft]] = []

        for row in rows:
            draft = row.draft
            existing_id = taken_ids.get(draft.username)
            try:
                if draft.username in claimed_names:
                    raise UsernameTaken(draft.username)
                if not emails.free(draft.email, existing_id):
                    raise EmailTaken(draft.email or "")
                if not phones.free(draft.phone, existing_id):
                    raise PhoneTaken(draft.phone or "")
                if existing_id is not None:
                    if not update_support:
                        raise UsernameTaken(draft.username)
                    _ensure_not_super_admin(existing_id)
            except UserError as exc:
                failures.append(ImportFailure(row.number, _failure_message(exc)))
                continue

            # 全过了才登记，被拒的那一行不该把它填的邮箱占住
            claimed_names.add(draft.username)
            emails.take(draft.email)
            phones.take(draft.phone)
            if existing_id is None:
                creating.append(_new_user(tenant_id, draft, password))
            else:
                updating.append((existing_id, draft))

        # 名额判定是单调的（人越多越容易超），所以整批攒完之后按最后一个要建的那个判一次就够。
        # 放在循环里是一行一条 sys_tenant 查询：那个查询走的是 tenant_id 列不是主键，identity
        # map 拦不住，八百行的文件就是八百条。判定本身仍然按批内已新增的个数往前推，不重查
        # 全表 count。租户停用、过期也在这一步一起报，整批中断。
        if creating:
            await self._tenants.ensure_can_accept_new_user(tenant_id, used + len(creating) - 1)

        await self._apply_updates(updating)
        await self._repository.add_all(creating)
        await self._session.commit()

        return ImportTally(len(creating), len(updating), tuple(failures))

    async def _apply_updates(self, updating: Sequence[tuple[int, UserDraft]]) -> None:
        """覆盖已有账号。整批取回来再逐个改字段，取用户行不再是一行一条 SQL。"""
        if not updating:
            return
        found = await self._repository.find_by_ids([user_id for user_id, _ in updating])
        rows = {user.id: user for user in found}
        for user_id, draft in updating:
            _apply(rows[user_id], draft)

    async def _import_password_hash(self) -> str:
        """这次导入共用的初始密码哈希，只算一遍。

        bcrypt 一次 176ms（cost 12），一行算一次的话 500 行就是 88 秒，而且是同步 CPU，跑在
        事件循环里，这段时间整个进程都在等。这批账号的明文密码本来就是同一个（配置里那个），
        算 500 遍得到的是 500 个不同的盐，除了耗时没换来任何东西：谁拿到库都能用那个已知的
        默认密码试出这批账号，用不着比对哈希是否相同。

        缓存在实例上而不是算完传参：service 是每请求一个，一次导入分多批调进来，缓存的
        生命周期正好是一次导入。参数表也因此一次导入只读一遍。

        读参数放在这里而不是装配处：那时候租户上下文还没设——它由 `CurrentUserDep` 设，而
        FastAPI 不保证先解析哪个依赖，读到的会是随便哪家租户的初始密码。

        用户自己改过密码之后，那一行的哈希由 `reset_password` 单独算，和这里无关。

        空的初始密码存哨兵值，不是 hash_password("")：后者是个合法哈希，谁拿空密码都能登进来。
        """
        if self._import_password_hashed is None:
            plain = await self._configs.value_of(
                INIT_PASSWORD_KEY, default=self._import_password_default
            )
            self._import_password_hashed = hash_password(plain) if plain else ""
        return self._import_password_hashed

    async def _import_row_by_row(
        self, tenant_id: str, rows: Sequence[UserImport], update_support: bool
    ) -> ImportTally:
        """逐行导入，一行一个事务。整批插入撞上唯一索引之后靠它定位到具体哪一行。"""
        tally = ImportTally()
        for row in rows:
            try:
                tally = tally.merge(await self._import_one(tenant_id, row.draft, update_support))
            except UserError as exc:
                # 这一行的事务已经废了，不回滚的话后面每一行都会撞在同一个失效会话上
                await self._session.rollback()
                tally = tally.merge(
                    ImportTally(failures=(ImportFailure(row.number, _failure_message(exc)),))
                )
        return tally

    async def _import_one(
        self, tenant_id: str, draft: UserDraft, update_support: bool
    ) -> ImportTally:
        existing = await self._repository.find_id_by_username(draft.username)
        if existing is None:
            # 密码在这里补上而不是让 API 层填：这是"导进来的账号怎么起步"的业务规则，
            # 换一种起步方式（随机密码、发邀请链接）时不该动到接口。
            await self._create(tenant_id, draft, await self._import_password_hash())
            return ImportTally(created=1)
        if not update_support:
            raise UsernameTaken(draft.username)
        # 覆盖已有账号不带密码，update 也不读它，那个人手里的密码继续有效
        await self.update(existing, draft)
        return ImportTally(updated=1)

    async def delete(self, user_ids: Sequence[int], *, operator_id: int) -> None:
        """软删一批用户，连他们的角色和岗位关联一起清掉。有一条过不了就整批都不删。

        不存在的 id 抛 404 而不是静默跳过：批量删是从列表页勾出来的，勾中的人已经不在库里
        说明这一页的数据过期了，静默成功会让操作者以为自己删掉了别的东西。
        """
        users = await self._repository.find_by_ids(user_ids)
        found = {user.id for user in users}
        missing = [user_id for user_id in user_ids if user_id not in found]
        if missing:
            raise UserNotFound(missing[0])

        # 先把整批都校验完再动手。边查边改的话，第 3 条不合格时前两条已经被标成删除，那两个
        # 实体留在会话里，下一条查询触发的 autoflush 就把它们写进去了。
        for user in users:
            _ensure_not_super_admin(user.id)
            if user.id == operator_id:
                raise SelfDeletionRejected(user.id)
            await _ensure_visible(self._repository, user.id)

        for user in users:
            user.mark_deleted()
        await self._repository.delete_bindings_of(found)
        await self._session.commit()

    async def reset_password(self, user_id: int, password: str) -> None:
        """重置一个人的密码。明文只到这一层，落库的是哈希。"""
        user = await self._require_editable(user_id)

        user.password = hash_password(password)
        await self._session.commit()

    async def change_status(self, user_id: int, status: Status) -> None:
        """只改账号状态。停用之后这个人手里的令牌最多再撑一个访问令牌的有效期。"""
        user = await self._require_editable(user_id)

        user.status = status
        await self._session.commit()

    async def assign_roles(self, user_id: int, role_ids: Sequence[int]) -> None:
        """把这个人的角色整体换成给定的这批。"""
        await self._require_editable(user_id)
        await self._roles.ensure_assignable_to(role_ids, user_id=user_id)

        await self._repository.replace_role_bindings(user_id, role_ids)
        await self._session.commit()

    async def _require_editable(self, user_id: int) -> User:
        """取一个能改的用户行。超管账号一律拦掉，够不着的账号也拦掉。

        改号、重置密码、改状态、授权角色都从这里进，对应 RuoYi 在 `SysUserController` 那几个
        入口上逐个调的 `checkUserDataScope`。
        """
        _ensure_not_super_admin(user_id)
        user = await self._repository.find_by_id(user_id)
        if user is None:
            raise UserNotFound(user_id)
        # 排在存在性之后：`count_visible` 分不出"不存在"和"看不见"，先校验的话一个打错的 id
        # 会报成没权限。
        await _ensure_visible(self._repository, user_id)
        return user

    async def _ensure_unique(self, draft: UserDraft, *, user_id: int | None) -> None:
        """三条查重。`user_id` 为 None 表示这是新增。

        手机号和邮箱只在填了的时候查：没填的存 NULL，两行 NULL 在唯一性上不算冲突。
        """
        if await self._repository.exists_username(draft.username, exclude_id=user_id):
            raise UsernameTaken(draft.username)
        if draft.phone and await self._repository.exists_phone(draft.phone, exclude_id=user_id):
            raise PhoneTaken(draft.phone)
        if draft.email and await self._repository.exists_email(draft.email, exclude_id=user_id):
            raise EmailTaken(draft.email)

    async def _ensure_dept_exists(self, dept_id: int | None) -> None:
        """挂到一个不存在的部门上，这个人在按部门筛的列表里从此一次都不会出现。"""
        if dept_id is not None:
            await self._depts.get(dept_id)

    async def _checked_post_ids(self, post_ids: Collection[int]) -> set[int]:
        """勾中的岗位都得是真实存在、而且当前账号够得着的。"""
        existing = await self._posts.existing_ids(post_ids)
        missing = [post_id for post_id in post_ids if post_id not in existing]
        if missing:
            raise UnknownPostAssigned(missing[0])
        # 够不够得着由岗位模块判：数据范围限在本部门的人，不能把别的部门的岗位挂到人身上。
        await self._posts.ensure_assignable(post_ids)
        return set(post_ids)


def _new_user(tenant_id: str, draft: UserDraft, password: str) -> User:
    """整批导入用的新用户行。密码收的是算好的哈希，不是明文。"""
    user = _apply(User(tenant_id=tenant_id), draft)
    user.password = password
    return user


def _apply(user: User, draft: UserDraft) -> User:
    """把入参写到用户行上。新增和修改共用，漏字段的话两边会各漏各的。

    不碰 password：新增时由调用方单独算哈希写进去，修改那条路根本不带密码。
    """
    user.username = draft.username
    user.nickname = draft.nickname
    user.dept_id = draft.dept_id
    user.email = draft.email
    user.phonenumber = draft.phone
    user.sex = draft.sex
    user.status = draft.status
    user.remark = draft.remark
    return user


class _UniqueColumn:
    """整批导入时一个唯一列的记账本：库里谁占着，加上这一批前面几行占掉的。

    文件自己内部的重复也要拦。两行填了同一个邮箱时，逐行走会撞唯一索引，而整批插入是两行
    一起进 add_all，等到 flush 才炸，那时已经分不清是哪一行填错了。
    """

    def __init__(self, owners: dict[str, int]) -> None:
        self._owners = owners
        self._claimed: set[str] = set()

    def free(self, value: str | None, own_id: int | None) -> bool:
        """这个值还能不能用。空值一律放行：没填的存 NULL，两行 NULL 不算冲突。

        `own_id` 是这一行要覆盖的那个账号，值本来就是他自己的不算被占。
        """
        if not value:
            return True
        if value in self._claimed:
            return False
        owner = self._owners.get(value)
        return owner is None or owner == own_id

    def take(self, value: str | None) -> None:
        if value:
            self._claimed.add(value)


def _drafts(rows: Sequence[UserImport]) -> list[UserDraft]:
    return [row.draft for row in rows]


def _failure_message(exc: UserError) -> str:
    """这一行的失败原因写成用户看得懂的话。

    用异常映射表里那句对外文案，和单条新增失败时客户端收到的完全一致。原始异常消息带着
    账号名等输入内容，明细可能被下载、转发，不往里放。
    """
    mapping = resolve_error_mapping(exc)
    return public_message_for(exc, mapping) if mapping is not None else "导入失败"


def _ensure_not_super_admin(user_id: int) -> None:
    if user_id == SUPER_ADMIN_ID:
        raise SuperAdminUserProtected(user_id)


async def _ensure_visible(repository: UserRepository, user_id: int) -> None:
    """这个账号在不在当前操作者的数据权限范围内，对应 RuoYi 的 `checkUserDataScope`。

    写成模块级函数是因为查询和管理两个 service 都要用它，而那两个类之间没有依赖关系，为这
    三行让其中一个持有另一个不划算。
    """
    if await repository.count_visible(user_id) == 0:
        raise UserDataScopeDenied(user_id)
