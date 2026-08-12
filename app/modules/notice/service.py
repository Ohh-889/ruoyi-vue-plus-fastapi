"""通知公告模块的用例入口。外部模块只调这里的方法，不碰 models.py 和 repository.py。

创建人的账号名在 user 上下文里，走它的用例入口（`UserService`）：列表要把审计列上的
`create_by` 显示成人名，按创建人筛选又要反过来把人名换成 id。

新增公告会顺带推一条实时消息给本租户的在线用户，见 `_announce`。那句话里的中文类型名走 dict
上下文的用例入口（`DictDataService.label_of`），它是可以在后台改的数据。
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow
from app.core.tenant import get_current_tenant_id
from app.infra.realtime import send_to_all
from app.modules.dict.service import DictDataService
from app.modules.notice.constants import (
    NOTICE_PUBLISHED,
    NOTICE_TYPE_DICT,
    NoticeStatus,
    NoticeType,
)
from app.modules.notice.exceptions import NoticeNotFound
from app.modules.notice.listing import NoticeCriteria
from app.modules.notice.models import Notice
from app.modules.notice.repository import NoticeRepository
from app.modules.user.service import UserService

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class NoticeDraft:
    """新增和修改共用的入参。默认值和建表时的默认值一致。"""

    notice_title: str
    notice_type: NoticeType
    notice_content: str | None = None
    status: NoticeStatus = NoticeStatus.NORMAL
    remark: str | None = None


@dataclass(frozen=True, slots=True)
class NoticeView:
    """一条公告的对外视图。`create_by_name` 是查用户表补上的，查不到时是空串。"""

    id: int
    notice_title: str
    notice_type: str
    notice_content: str | None
    status: str
    remark: str | None
    create_by: int | None
    created_at: datetime | None
    create_by_name: str


def _apply(notice: Notice, draft: NoticeDraft) -> Notice:
    """把入参写到公告行上。新增和修改共用，漏字段的话两边会各漏各的。"""
    notice.notice_title = draft.notice_title
    notice.notice_type = draft.notice_type
    notice.notice_content = draft.notice_content
    notice.status = draft.status
    notice.remark = draft.remark
    return notice


def _view(notice: Notice, create_by_name: str) -> NoticeView:
    return NoticeView(
        id=notice.id,
        notice_title=notice.notice_title,
        notice_type=notice.notice_type,
        notice_content=notice.notice_content,
        status=notice.status,
        remark=notice.remark,
        create_by=notice.create_by,
        created_at=notice.created_at,
        create_by_name=create_by_name,
    )


class NoticeService:
    def __init__(
        self,
        session: AsyncSession,
        repository: NoticeRepository,
        users: UserService,
        dicts: DictDataService,
    ) -> None:
        self._session = session
        self._repository = repository
        self._users = users
        self._dicts = dicts

    async def list_notices(
        self, criteria: NoticeCriteria, page: PageWindow
    ) -> PageResult[NoticeView]:
        """分页查公告，并批量补齐创建人账号名。"""
        create_by = None
        if criteria.create_by_name:
            create_by = await self._users.id_of_username(criteria.create_by_name)
            if create_by is None:
                # 按一个不存在的账号筛，结果只能是空。回全量会让操作者以为筛选没生效。
                return PageResult(records=[], total=0)

        result = await self._repository.page(criteria, page, create_by=create_by)
        return PageResult(records=await self._views(result.records), total=result.total)

    async def get(self, notice_id: int) -> NoticeView:
        """按 id 取一条公告，没有就抛 `NoticeNotFound`。"""
        notice = await self._require(notice_id)
        return _view(notice, await self._name_of(notice.create_by))

    async def create(self, draft: NoticeDraft) -> NoticeView:
        """新增公告。一次调用一个事务。"""
        notice = _apply(Notice(), draft)

        await self._repository.add(notice)
        await self._session.commit()
        # 回读一次才有 created_at 和 create_by：前者是数据库的 CURRENT_TIMESTAMP，后者由
        # before_flush 填，MySQL 又不支持 INSERT ... RETURNING，写完这两列在实例上仍是空的。
        # 不显式取，读它们的时候会触发一次惰性加载，异步下直接抛 MissingGreenlet —— 而那时行
        # 已经提交了，客户端看到 500 但公告其实建成功了。
        await self._session.refresh(notice)
        await self._announce(draft)
        return _view(notice, await self._name_of(notice.create_by))

    async def update(self, notice_id: int, draft: NoticeDraft) -> NoticeView:
        """修改公告。一次调用一个事务。创建人不跟着改，公告是谁发的不因为改了标题而变。"""
        notice = _apply(await self._require(notice_id), draft)

        await self._session.commit()
        return _view(notice, await self._name_of(notice.create_by))

    async def delete(self, notice_ids: Sequence[int]) -> None:
        """删一批公告。一次调用一个事务，有一条不存在就整批都不删。

        RuoYi 会把不存在的 id 静默跳过，这里抛 404：批量删是从列表页勾出来的，勾中的公告已经
        不在库里说明这一页的数据过期了，静默成功会让操作者以为自己删掉了别的东西。
        """
        notices = await self._repository.find_by_ids(notice_ids)
        found = {notice.id for notice in notices}
        missing = [notice_id for notice_id in notice_ids if notice_id not in found]
        if missing:
            raise NoticeNotFound(missing[0])

        await self._repository.delete_by_ids(notice_ids)
        await self._session.commit()

    async def _announce(self, draft: NoticeDraft) -> None:
        """把新公告推给本租户的在线用户，对应 RuoYi 新增之后那句 `SseMessageUtils.publishAll`。

        必须带上当前租户号：`send_to_all` 不传租户是所有租户都收得到，那会把这个租户的公告
        标题推到别人的屏幕上。

        建的时候就是关闭状态的不推：关闭意味着不对外展示，推出去等于绕开了这个状态。

        推送失败只记日志。公告已经提交了，为一条推不出去的消息回 500，操作者会以为没建成功，
        再点一次就是两条公告。查字典也在 try 里面：它要读 redis，读不到照样得让这次新增成功。
        """
        if draft.status is not NoticeStatus.NORMAL:
            return
        try:
            label = await self._dicts.label_of(NOTICE_TYPE_DICT, draft.notice_type)
            # 字典里没配这个取值时推纯标题。RuoYi 取不到 label 回空串，拼出来是 "[] 标题"，
            # 那个方括号在用户屏幕上看着像 bug。
            text = f"[{label}] {draft.notice_title}" if label else draft.notice_title
            await send_to_all(
                text,
                message_type=NOTICE_PUBLISHED,
                tenant_id=get_current_tenant_id(),
            )
        except Exception:
            logger.exception("公告推送失败", notice_title=draft.notice_title)

    async def _require(self, notice_id: int) -> Notice:
        notice = await self._repository.find_by_id(notice_id)
        if notice is None:
            raise NoticeNotFound(notice_id)
        return notice

    async def _name_of(self, create_by: int | None) -> str:
        if create_by is None:
            return ""
        return (await self._users.usernames_of([create_by])).get(create_by, "")

    async def _views(self, notices: Collection[Notice]) -> list[NoticeView]:
        """一次把创建人账号名查齐，不逐行去问。"""
        names = await self._users.usernames_of(
            {notice.create_by for notice in notices if notice.create_by is not None}
        )
        return [
            _view(notice, names.get(notice.create_by, "") if notice.create_by is not None else "")
            for notice in notices
        ]
