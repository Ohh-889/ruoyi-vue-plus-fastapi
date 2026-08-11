"""客户端模块的用例入口。外部模块只调这两个类，不碰 models.py 和 repository.py。

读和写分成两个类：

- `ClientService` —— 登录时的授权校验和客户端管理页的查询，构造不需要会话。
- `ClientAdminService` —— 客户端管理的增删改，一次调用一个事务。

分开是因为登录路上的 auth 模块拿的是前者：写用例的依赖挂上去之后，登录的对象图会连带拖上
会话和一堆写侧的东西。

登录那条校验的规则本体在 `Client` 上，这一层只负责把行取出来、按顺序调用。
"""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow, iter_pages
from app.modules.client.constants import (
    DEFAULT_ACTIVE_TIMEOUT_SECONDS,
    DEFAULT_TOKEN_TIMEOUT_SECONDS,
    EXPORT_PAGE_SIZE,
    GRANT_TYPE_SEPARATOR,
)
from app.modules.client.exceptions import (
    ClientKeyDuplicated,
    ClientNotFound,
    ClientRecordNotFound,
)
from app.modules.client.listing import ClientCriteria
from app.modules.client.models import Client
from app.modules.client.repository import ClientRepository
from app.shared.enums import Status


@dataclass(frozen=True, slots=True)
class AuthorizedClient:
    """一个已经过校验的端，是本模块给外部模块的契约。

    身份加会话时长，没有 client_secret，也没有状态字段。给出去实体的话，调用方迟早会自己判
    `status`，那条规则就散到模块外面去了。

    时长两项在这里，是因为签发令牌的人必须知道这个端配的是多久，而 `active_timeout` /
    `timeout` 两列上"-1 和 0 都算不限"的解读属于本模块（见 `Client` 上那两个属性）。
    传原始秒数出去的话，那条解读迟早在调用方那边被重写一遍。

    两项都没有默认值，构造时必须写出来：`None` 在这里的意思是"这个端配的就是不限"，给了
    默认值之后，"忘了填"和"配了不限"长得一模一样，而后者签出来的是一批永不过期的 redis key。
    """

    client_id: str
    client_key: str | None
    device_type: str | None
    # 短令牌（访问令牌）多久过期，None 表示不设期限
    access_ttl: timedelta | None
    # 长令牌（刷新令牌）多久过期，也就是整条会话的寿命，None 表示不限
    session_ttl: timedelta | None


@dataclass(frozen=True, slots=True)
class ClientDraft:
    """新增和修改共用的入参。默认值和建表时的默认值一致。"""

    client_key: str
    client_secret: str
    grant_types: tuple[str, ...]
    device_type: str | None = None
    active_timeout: int = DEFAULT_ACTIVE_TIMEOUT_SECONDS
    timeout: int = DEFAULT_TOKEN_TIMEOUT_SECONDS
    status: Status = Status.NORMAL


@dataclass(frozen=True, slots=True)
class ClientView:
    """一个客户端的对外视图。

    没有创建时间：`SysClientVo` 上就没有这一列，管理页也不显示。
    """

    id: int
    client_id: str | None
    client_key: str | None
    client_secret: str | None
    grant_types: list[str]
    device_type: str | None
    active_timeout: int
    timeout: int
    status: str


def _view(row: Client) -> ClientView:
    return ClientView(
        id=row.id,
        client_id=row.client_id,
        client_key=row.client_key,
        client_secret=row.client_secret,
        grant_types=row.grant_types,
        device_type=row.device_type,
        active_timeout=row.active_timeout,
        timeout=row.timeout,
        status=row.status,
    )


def _apply(row: Client, draft: ClientDraft) -> Client:
    """把入参写到客户端行上。新增和修改共用，漏字段的话两边会各漏各的。

    不碰 client_id：那一串是新增时算出来的，见 `_generate_client_id`。
    """
    row.client_key = draft.client_key
    row.client_secret = draft.client_secret
    row.grant_type = GRANT_TYPE_SEPARATOR.join(draft.grant_types)
    row.device_type = draft.device_type
    row.active_timeout = draft.active_timeout
    row.timeout = draft.timeout
    row.status = draft.status
    return row


def _generate_client_id(client_key: str, client_secret: str) -> str:
    """算法沿用 RuoYi 的 `SecureUtil.md5(clientKey + clientSecret)`。

    换成随机串会更好，但迁过来的部署里这一串已经烧在各个端的配置文件里了，重算一遍等于把
    它们全挡在门外。这里不是在做密码学，md5 只是拿来生成一个固定长度的标识。
    """
    raw = f"{client_key}{client_secret}".encode()
    return hashlib.md5(raw, usedforsecurity=False).hexdigest()


class ClientService:
    """登录时的授权校验，加客户端管理页的查询。别的模块拿到的就是这个类。"""

    def __init__(self, repository: ClientRepository) -> None:
        self._repository = repository

    async def ensure_grant_allowed(self, client_id: str, grant_type: str) -> AuthorizedClient:
        """这个端能不能用这种方式登录：客户端存在、开通了这种授权类型、没被停用。

        放在校验账号密码之前：一个没登记的端或者停掉的端，密码对不对都不该让它登进来，
        更不该让它拿登录接口去试密码。

        通过时返回这个端是谁，外加它配的会话时长。调用方要拿 client_key / device_type 记进
        登录日志和在线会话，拿两个时长去签令牌，单独再查一次是同一行数据。
        """
        client = await self._repository.find_by_client_id(client_id)
        if client is None:
            raise ClientNotFound(client_id)
        client.ensure_grant_allowed(grant_type)

        return AuthorizedClient(
            client_id=client_id,
            client_key=client.client_key,
            device_type=client.device_type,
            access_ttl=client.access_ttl,
            session_ttl=client.session_ttl,
        )

    async def list_clients(
        self, criteria: ClientCriteria, page: PageWindow
    ) -> PageResult[ClientView]:
        """分页查客户端。"""
        result = await self._repository.page(criteria, page)
        return result.map(_view)

    def iter_export_pages(
        self, criteria: ClientCriteria, *, size: int = EXPORT_PAGE_SIZE
    ) -> AsyncIterator[list[ClientView]]:
        """按页交出导出数据，整张表不同时进内存。"""
        return iter_pages(lambda window: self.list_clients(criteria, window), size=size)

    async def get(self, record_id: int) -> ClientView:
        """按主键取一个客户端，没有就抛 `ClientRecordNotFound`。"""
        row = await self._repository.find_by_id(record_id)
        if row is None:
            raise ClientRecordNotFound(record_id)
        return _view(row)


class ClientAdminService:
    """客户端管理的增删改。一次调用一个事务。"""

    def __init__(self, session: AsyncSession, repository: ClientRepository) -> None:
        self._session = session
        self._repository = repository

    async def create(self, draft: ClientDraft) -> ClientView:
        """新增客户端，client_id 由 key 和秘钥算出来。"""
        await self._ensure_key_free(draft.client_key, exclude_id=None)

        row = _apply(Client(), draft)
        row.client_id = _generate_client_id(draft.client_key, draft.client_secret)
        await self._repository.add(row)

        await self._session.commit()
        return _view(row)

    async def update(self, record_id: int, draft: ClientDraft) -> ClientView:
        """修改客户端。client_id 保持不动。

        改了 key 或秘钥也不重算 client_id：已经装出去的端拿的就是这一串，跟着变等于让它们
        下一次登录全部被拒。所以 client_id 只在新增时和 key、秘钥有关系，之后是一个不透明
        的标识。
        """
        row = await self._require(record_id)
        await self._ensure_key_free(draft.client_key, exclude_id=record_id)

        _apply(row, draft)
        await self._session.commit()
        return _view(row)

    async def change_status(self, client_id: str, status: Status) -> ClientView:
        """只改状态。按 client_id 定位，和 RuoYi 的 `updateClientStatus` 一致。

        停用之后已经登进来的人不会立刻掉线，会话躺在 redis 里不再回查这张表，最长会多撑一个
        刷新令牌的有效期。
        """
        row = await self._repository.find_by_client_id(client_id)
        if row is None:
            raise ClientRecordNotFound(client_id)

        row.status = status
        await self._session.commit()
        return _view(row)

    async def delete(self, record_ids: Sequence[int]) -> None:
        """软删一批客户端。有一条过不了就整批都不删。

        RuoYi 会把不存在的 id 静默跳过，这里抛 404：批量删是从列表页勾出来的，勾中的客户端
        已经不在库里说明这一页的数据过期了，静默成功会让操作者以为自己删掉了别的东西。
        """
        rows = await self._repository.find_by_ids(record_ids)
        found = {row.id for row in rows}
        missing = [record_id for record_id in record_ids if record_id not in found]
        if missing:
            raise ClientRecordNotFound(missing[0])

        for row in rows:
            row.mark_deleted()
        await self._session.commit()

    async def _require(self, record_id: int) -> Client:
        row = await self._repository.find_by_id(record_id)
        if row is None:
            raise ClientRecordNotFound(record_id)
        return row

    async def _ensure_key_free(self, client_key: str, *, exclude_id: int | None) -> None:
        """key 唯一是这张表的不变量：登录认的是 client_id，而它由 key 和秘钥算出来，key 重了
        就会出现两行同 id 的客户端，登录取到哪一行全看数据库的心情。
        """
        if await self._repository.exists_key(client_key=client_key, exclude_id=exclude_id):
            raise ClientKeyDuplicated(client_key)
