from collections.abc import AsyncIterator, Collection, Iterator

import pytest
from sqlalchemy import Engine, create_engine
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base
from app.modules.config.constants import INIT_PASSWORD_KEY
from app.modules.dept.repository import DeptRepository
from app.modules.dept.service import DeptService
from app.modules.tenant.exceptions import TenantAccountLimitReached
from app.modules.user.directory import UserDirectory
from app.modules.user.models import User
from app.modules.user.ports import AvatarUpload, StoredAvatar
from app.modules.user.repository import UserRepository
from app.modules.user.service import UserAdminService, UserProfileService, UserService
from tests.modules.config.conftest import FakeConfigService

# 导入时给新账号设的初始密码，测试里当成参数表里配着的那个值。写死一个，不跟着 .env 走。
IMPORT_PASSWORD = "imported-s3cret"

# 环境变量那份兜底。默认的 fixture 里它和表里的值不一样，用例真去读了兜底就会红。
UNUSED_FALLBACK_PASSWORD = "fallback-never-used"


@pytest.fixture
def engine() -> Iterator[Engine]:
    """内存 sqlite。唯一约束和默认值都要真的走一遍 SQL 才算验证过。"""
    created = create_engine("sqlite://")
    Base.metadata.create_all(created)

    yield created

    created.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with Session(engine) as opened:
        yield opened


@pytest.fixture
async def async_engine() -> AsyncIterator[AsyncEngine]:
    """仓储和用例跑在异步会话上，模型测试那两个 fixture 是同步的，不能共用。

    StaticPool 让整个引擎只用一条连接，否则每条连接各拿一个空库，建完表的那条一还回去表
    就没了。也正因为只有一条连接，另开一个会话读得到已提交的数据。
    """
    created = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with created.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield created

    await created.dispose()


@pytest.fixture
async def async_session(async_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with AsyncSession(async_engine, expire_on_commit=False) as opened:
        yield opened


@pytest.fixture
def repository(async_session: AsyncSession) -> UserRepository:
    return UserRepository(async_session)


@pytest.fixture
def service(async_session: AsyncSession, repository: UserRepository) -> UserService:
    # 部门用真的，不用替身：`dept_name` 要不要跟着身份出来，只有连着库才验得出来
    depts = DeptService(DeptRepository(async_session), UserDirectory(UserRepository(async_session)))
    return UserService(async_session, repository, depts)


class StubAvatarStore:
    """头像文件库的替身。`ports.AvatarStore` 那一个方法，存进来的都记下来。"""

    def __init__(self) -> None:
        self.saved: list[AvatarUpload] = []
        self.next_id = 900

    async def save(self, upload: AvatarUpload) -> StoredAvatar:
        self.saved.append(upload)
        self.next_id += 1
        return StoredAvatar(id=self.next_id, url=f"https://cdn.test/{self.next_id}.png")


@pytest.fixture
def avatars() -> StubAvatarStore:
    return StubAvatarStore()


@pytest.fixture
def profile_service(
    async_session: AsyncSession, repository: UserRepository, avatars: StubAvatarStore
) -> UserProfileService:
    # 部门用真的：改完资料回的那一行要带 dept_name，替身验不出来
    depts = DeptService(DeptRepository(async_session), UserDirectory(UserRepository(async_session)))
    return UserProfileService(async_session, repository, depts, avatars)


class StubRoleCatalog:
    """角色目录的替身。`ports.RoleCatalog` 那一个方法，默认放行。"""

    def __init__(self) -> None:
        self.asked: list[tuple[tuple[int, ...], int | None]] = []
        self.refusal: Exception | None = None

    async def ensure_assignable_to(self, role_ids: Collection[int], *, user_id: int | None) -> None:
        self.asked.append((tuple(role_ids), user_id))
        if self.refusal is not None:
            raise self.refusal


class StubPostCatalog:
    """岗位目录的替身。`known` 之外的 id 一律当成不存在，`refusal` 模拟够不着。"""

    def __init__(self, known: Collection[int] = ()) -> None:
        self.known = set(known)
        self.refusal: Exception | None = None

    async def existing_ids(self, post_ids: Collection[int]) -> set[int]:
        return {post_id for post_id in post_ids if post_id in self.known}

    async def ensure_assignable(self, post_ids: Collection[int]) -> None:
        if post_ids and self.refusal is not None:
            raise self.refusal


class StubTenantQuota:
    """租户名额的替身。`limit` 为 None 表示不限。"""

    def __init__(self, limit: int | None = None) -> None:
        self.limit = limit
        self.counts: list[int] = []

    async def ensure_can_accept_new_user(self, tenant_id: str, current_user_count: int) -> None:
        self.counts.append(current_user_count)
        if self.limit is not None and current_user_count >= self.limit:
            raise TenantAccountLimitReached(tenant_id, self.limit)


@pytest.fixture
def roles() -> StubRoleCatalog:
    return StubRoleCatalog()


@pytest.fixture
def posts() -> StubPostCatalog:
    return StubPostCatalog(known={4, 5})


@pytest.fixture
def tenants() -> StubTenantQuota:
    return StubTenantQuota()


def make_admin_service(
    async_session: AsyncSession,
    repository: UserRepository,
    roles: StubRoleCatalog,
    posts: StubPostCatalog,
    tenants: StubTenantQuota,
    *,
    configured_password: str | None = IMPORT_PASSWORD,
    fallback_password: str = UNUSED_FALLBACK_PASSWORD,
) -> UserAdminService:
    """`configured_password=None` 表示参数表里没有 `sys.user.initPassword` 这一条。"""
    values = {} if configured_password is None else {INIT_PASSWORD_KEY: configured_password}
    # 部门同样用真的：挂到不存在的部门上要真的抛，替身验不出来
    return UserAdminService(
        async_session,
        repository,
        DeptService(DeptRepository(async_session), UserDirectory(UserRepository(async_session))),
        tenants,  # type: ignore[arg-type]
        roles,
        posts,
        FakeConfigService(values),
        import_password_default=fallback_password,
    )


@pytest.fixture
def admin_service(
    async_session: AsyncSession,
    repository: UserRepository,
    roles: StubRoleCatalog,
    posts: StubPostCatalog,
    tenants: StubTenantQuota,
) -> UserAdminService:
    return make_admin_service(async_session, repository, roles, posts, tenants)


@pytest.fixture
def admin_service_without_initial_password(
    async_session: AsyncSession,
    repository: UserRepository,
    roles: StubRoleCatalog,
    posts: StubPostCatalog,
    tenants: StubTenantQuota,
    monkeypatch: pytest.MonkeyPatch,
) -> UserAdminService:
    """模拟全新部署，隔离本机的导入密码配置。"""
    monkeypatch.delenv("USER_IMPORT_DEFAULT_PASSWORD", raising=False)
    return make_admin_service(
        async_session,
        repository,
        roles,
        posts,
        tenants,
        configured_password="",
        fallback_password=Settings(_env_file=None).user_import_default_password,
    )


def make_user(
    tenant_id: str = DEFAULT_TENANT_ID, username: str = "alice", **overrides: object
) -> User:
    """只填必填列，其余留默认值。用例关心哪一列就自己传哪一列。"""
    return User(tenant_id=tenant_id, username=username, **overrides)
