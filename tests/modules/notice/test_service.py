"""公告的查询、增删改，以及它和用户模块之间那两步。"""

import json
from collections.abc import Iterator

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageWindow, SortDirection, SortItem
from app.core.tenant import tenant_scope
from app.infra.realtime import ConnectionRegistry, set_registry
from app.modules.dict.service import DictDataService
from app.modules.notice.constants import NoticeStatus, NoticeType
from app.modules.notice.exceptions import NoticeNotFound
from app.modules.notice.listing import NoticeCriteria
from app.modules.notice.models import Notice
from app.modules.notice.service import NoticeDraft, NoticeService
from tests.modules.notice.conftest import a_notice, a_user, notice_type_labels, store

FIRST_PAGE = PageWindow(current=1, size=10)


def a_draft(**overrides: object) -> NoticeDraft:
    fields: dict[str, object] = {
        "notice_title": "维护通知",
        "notice_type": NoticeType.NOTIFICATION,
    }
    fields.update(overrides)
    return NoticeDraft(**fields)  # type: ignore[arg-type]


async def test_the_list_filters_on_every_condition(
    service: NoticeService, session: AsyncSession
) -> None:
    await store(
        session,
        a_notice(1, title="维护通知", notice_type=NoticeType.NOTIFICATION),
        a_notice(2, title="新版本发布", notice_type=NoticeType.ANNOUNCEMENT),
        a_notice(
            3,
            title="停机维护",
            notice_type=NoticeType.NOTIFICATION,
            status=NoticeStatus.CLOSED,
        ),
    )

    everything = await service.list_notices(NoticeCriteria(), FIRST_PAGE)
    assert [notice.id for notice in everything.records] == [1, 2, 3]
    by_title = await service.list_notices(NoticeCriteria(notice_title="维护"), FIRST_PAGE)
    assert [notice.id for notice in by_title.records] == [1, 3]
    by_type = await service.list_notices(
        NoticeCriteria(notice_type=NoticeType.ANNOUNCEMENT), FIRST_PAGE
    )
    assert [notice.id for notice in by_type.records] == [2]
    closed = await service.list_notices(NoticeCriteria(status=NoticeStatus.CLOSED), FIRST_PAGE)
    assert [notice.id for notice in closed.records] == [3]


async def test_the_list_counts_every_match_but_returns_one_page(
    service: NoticeService, session: AsyncSession
) -> None:
    await store(session, *(a_notice(index, title=f"公告{index}") for index in range(1, 6)))

    page = await service.list_notices(NoticeCriteria(), PageWindow(current=2, size=2))

    assert page.total == 5
    assert [notice.id for notice in page.records] == [3, 4]


async def test_the_list_sorts_on_the_column_the_front_end_asks_for(
    service: NoticeService, session: AsyncSession
) -> None:
    await store(session, a_notice(1, title="a"), a_notice(2, title="b"))

    criteria = NoticeCriteria(sort=(SortItem(field="noticeTitle", direction=SortDirection.DESC),))
    page = await service.list_notices(criteria, FIRST_PAGE)

    # 默认按主键升序（1 在前），指定排序之后按标题倒序
    assert [notice.id for notice in page.records] == [2, 1]


async def test_the_list_shows_who_created_each_notice(
    service: NoticeService, session: AsyncSession
) -> None:
    await store(session, a_user(1, "admin"))
    await store(session, a_notice(1, create_by=1), a_notice(2, create_by=None))

    page = await service.list_notices(NoticeCriteria(), FIRST_PAGE)
    named = [(notice.id, notice.create_by_name) for notice in page.records]

    assert named == [(1, "admin"), (2, "")]


async def test_a_deleted_account_still_shows_up_as_the_creator(
    service: NoticeService, session: AsyncSession
) -> None:
    """账号注销之后，那条公告仍然要说得清是谁发的。"""
    await store(session, a_user(9, "leaver", deleted=True))
    await store(session, a_notice(1, create_by=9))

    page = await service.list_notices(NoticeCriteria(), FIRST_PAGE)

    assert page.records[0].create_by_name == "leaver"


async def test_the_list_can_be_filtered_by_the_creators_account_name(
    service: NoticeService, session: AsyncSession
) -> None:
    await store(session, a_user(1, "admin"), a_user(2, "alice"))
    await store(session, a_notice(1, create_by=1), a_notice(2, create_by=2))

    page = await service.list_notices(NoticeCriteria(create_by_name="alice"), FIRST_PAGE)

    assert [notice.id for notice in page.records] == [2]


async def test_an_account_name_nobody_has_matches_nothing(
    service: NoticeService, session: AsyncSession
) -> None:
    """回全量会让操作者以为筛选没生效。"""
    await store(session, a_notice(1, create_by=1))

    page = await service.list_notices(NoticeCriteria(create_by_name="nobody"), FIRST_PAGE)

    assert page.records == []
    assert page.total == 0


async def test_an_unknown_notice_cannot_be_read(service: NoticeService) -> None:
    with pytest.raises(NoticeNotFound):
        await service.get(404)


async def test_a_created_notice_comes_back_with_its_id_and_timestamp(
    service: NoticeService, session: AsyncSession
) -> None:
    view = await service.create(a_draft(notice_content="今晚 0 点停机"))

    assert view.id > 0
    # created_at 是数据库填的，写完要回读一次才有
    assert view.created_at is not None
    assert view.status == NoticeStatus.NORMAL
    assert (await session.scalar(select(Notice.notice_content))) == "今晚 0 点停机"


class RecordingRegistry(ConnectionRegistry):
    """只记下群发，不真的建连接。"""

    def __init__(self) -> None:
        super().__init__()
        self.broadcasts: list[tuple[str | None, str]] = []

    async def broadcast(self, message: str, *, tenant_id: str | None = None) -> int:
        self.broadcasts.append((tenant_id, message))
        return 1


@pytest.fixture
def pushed() -> Iterator[RecordingRegistry]:
    registry = RecordingRegistry()
    set_registry(registry)

    yield registry

    set_registry(None)


async def test_a_new_notice_is_pushed_to_the_online_users_of_its_tenant(
    service: NoticeService, session: AsyncSession, pushed: RecordingRegistry
) -> None:
    """带错租户号就会把这个租户的公告标题推到别人的屏幕上。"""
    with tenant_scope("000001"):
        await store(session, *notice_type_labels(tenant_id="000001"))

        await service.create(a_draft(notice_title="系统凌晨维护"))

    tenant_id, message = pushed.broadcasts[0]
    assert tenant_id == "000001"
    assert json.loads(message)["data"] == "[通知] 系统凌晨维护"


async def test_the_pushed_type_name_follows_the_dict(
    service: NoticeService, session: AsyncSession, pushed: RecordingRegistry
) -> None:
    """类型名是字典数据，运维在后台改了 label，推送文案要跟着变。"""
    await store(session, *notice_type_labels(notification="站内通知"))

    await service.create(a_draft(notice_title="系统凌晨维护"))

    assert json.loads(pushed.broadcasts[0][1])["data"] == "[站内通知] 系统凌晨维护"


async def test_a_type_missing_from_the_dict_is_pushed_without_the_prefix(
    service: NoticeService, pushed: RecordingRegistry
) -> None:
    """字典里没配这个取值时推纯标题：拼出来的 "[] 标题" 在用户屏幕上看着像 bug。"""
    await service.create(a_draft(notice_title="系统凌晨维护"))

    assert json.loads(pushed.broadcasts[0][1])["data"] == "系统凌晨维护"


async def test_a_failed_dict_lookup_does_not_undo_the_notice(
    service: NoticeService,
    session: AsyncSession,
    dicts: DictDataService,
    pushed: RecordingRegistry,
) -> None:
    """查字典要读 redis，读不到也只是少一句推送，公告已经提交了。"""

    async def explode(dict_type: str, dict_value: str) -> str | None:
        raise RuntimeError("redis 挂了")

    dicts.label_of = explode  # type: ignore[method-assign]

    view = await service.create(a_draft())

    assert (await session.scalar(select(Notice.id))) == view.id
    assert pushed.broadcasts == []


async def test_a_notice_created_closed_is_not_pushed(
    service: NoticeService, pushed: RecordingRegistry
) -> None:
    """关闭意味着不对外展示，推出去等于绕开了这个状态。"""
    await service.create(a_draft(status=NoticeStatus.CLOSED))

    assert pushed.broadcasts == []


async def test_a_failed_push_does_not_undo_the_notice(
    service: NoticeService, session: AsyncSession, pushed: RecordingRegistry
) -> None:
    """公告已经提交了，回 500 会让操作者再点一次，变成两条公告。"""

    async def explode(message: str, *, tenant_id: str | None = None) -> int:
        raise RuntimeError("推送通道挂了")

    pushed.broadcast = explode  # type: ignore[method-assign]

    view = await service.create(a_draft())

    assert view.id > 0
    assert (await session.scalar(select(Notice.id))) == view.id


async def test_an_updated_notice_keeps_its_creator(
    service: NoticeService, session: AsyncSession
) -> None:
    await store(session, a_user(1, "admin"))
    await store(session, a_notice(1, title="维护通知", create_by=1))

    view = await service.update(1, a_draft(notice_title="维护通知（改）"))

    assert view.notice_title == "维护通知（改）"
    assert view.create_by_name == "admin"


async def test_an_unknown_notice_cannot_be_updated(service: NoticeService) -> None:
    with pytest.raises(NoticeNotFound):
        await service.update(404, a_draft())


async def test_a_batch_delete_removes_them_all(
    service: NoticeService, session: AsyncSession
) -> None:
    await store(session, a_notice(1), a_notice(2), a_notice(3))

    await service.delete([1, 3])

    assert list((await session.scalars(select(Notice.id))).all()) == [2]


async def test_one_missing_id_stops_the_whole_batch(
    service: NoticeService, session: AsyncSession
) -> None:
    """勾中的公告已经不在库里，说明这一页的数据过期了。"""
    await store(session, a_notice(1), a_notice(2))

    with pytest.raises(NoticeNotFound):
        await service.delete([1, 404])

    assert list((await session.scalars(select(Notice.id))).all()) == [1, 2]
