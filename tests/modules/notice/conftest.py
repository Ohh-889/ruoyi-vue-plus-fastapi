from collections.abc import AsyncIterator

import pytest
from fakeredis import FakeServer
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base
from app.modules.dept.repository import DeptRepository
from app.modules.dept.service import DeptService
from app.modules.dict.cache import DictCache
from app.modules.dict.models import DictData
from app.modules.dict.repository import DictDataRepository, DictTypeRepository
from app.modules.dict.service import DictDataService
from app.modules.notice.constants import NOTICE_TYPE_DICT, NoticeStatus, NoticeType
from app.modules.notice.models import Notice
from app.modules.notice.repository import NoticeRepository
from app.modules.notice.service import NoticeService
from app.modules.user.directory import UserDirectory
from app.modules.user.models import User
from app.modules.user.repository import UserRepository
from app.modules.user.service import UserService
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    # 关掉 RETURNING，让 sqlite 的写入行为和 MySQL 一致：服务端默认值（created_at）在 INSERT
    # 之后不会跟着回来，用例得自己回读。开着的话这一整类问题在测试里全绿，一上 MySQL 就是
    # MissingGreenlet。
    engine.dialect.insert_returning = False
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        yield opened

    await engine.dispose()


@pytest.fixture
async def dicts(session: AsyncSession) -> AsyncIterator[DictDataService]:
    """真实的 DictDataService，缓存接 fakeredis。

    推送文案里的类型名是查字典拿的，换成替身就测不到"改了字典 label，推送跟着变"这条。
    """
    redis = FakePrefixedRedis(server=FakeServer(), key_prefix=PREFIX, decode_responses=True)
    yield DictDataService(
        session, DictDataRepository(session), DictTypeRepository(session), DictCache(redis)
    )
    await redis.aclose()


@pytest.fixture
def service(session: AsyncSession, dicts: DictDataService) -> NoticeService:
    """接的是真实的 UserService：账号名和用户 id 的两次互换都要跑到。"""
    depts = DeptService(DeptRepository(session), UserDirectory(UserRepository(session)))
    users = UserService(session, UserRepository(session), depts)
    return NoticeService(session, NoticeRepository(session), users, dicts)


def a_notice(
    notice_id: int,
    *,
    title: str = "维护通知",
    notice_type: NoticeType = NoticeType.NOTIFICATION,
    content: str | None = "维护内容",
    status: NoticeStatus = NoticeStatus.NORMAL,
    create_by: int | None = None,
    remark: str | None = None,
) -> Notice:
    return Notice(
        id=notice_id,
        tenant_id=DEFAULT_TENANT_ID,
        notice_title=title,
        notice_type=notice_type,
        notice_content=content,
        status=status,
        create_by=create_by,
        remark=remark,
    )


def a_user(user_id: int, username: str, *, deleted: bool = False) -> User:
    """公告的创建人。列表要把 create_by 显示成这个账号名。"""
    return User(
        id=user_id,
        tenant_id=DEFAULT_TENANT_ID,
        username=username,
        del_flag="1" if deleted else "0",
    )


def notice_type_labels(
    notification: str = "通知",
    announcement: str = "公告",
    *,
    tenant_id: str = DEFAULT_TENANT_ID,
) -> list[DictData]:
    """`sys_notice_type` 下的两条字典数据，新增公告时那句推送的类型名从这里来。

    默认取值和初始字典数据一致；传别的值就是模拟运维在后台把 label 改掉了。

    `tenant_id` 要跟着用例开的租户上下文走：跑全量测试时前面的接口测试已经把租户监听器挂上了，
    对不上的行会被过滤掉，而单独跑本目录时没挂，不传也能过——这条差异只在全量跑时炸。
    """
    return [
        DictData(
            id=index,
            tenant_id=tenant_id,
            dict_type=NOTICE_TYPE_DICT,
            dict_label=label,
            dict_value=value,
        )
        for index, (value, label) in enumerate(
            [(NoticeType.NOTIFICATION, notification), (NoticeType.ANNOUNCEMENT, announcement)],
            start=1,
        )
    ]


async def store(session: AsyncSession, *rows: object) -> None:
    session.add_all(rows)
    await session.commit()
