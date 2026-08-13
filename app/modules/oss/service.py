"""oss 模块的用例入口。外部模块只调这两个 service，不碰 models.py / repository.py /
storage.py。

`OssService` 管文件本身：上传、下载、列表、删除。`OssConfigService` 管"连哪个桶"那份配置。
分开是因为两者的权限完全不同 —— 配置里有 AccessKey，不该跟着文件权限一起发出去。

上传人的账号名在 user 上下文里，走它的用例入口（`UserService`）：审计列上留的是用户 id，
列表要显示成人名。

上传有两条路，下载只有一条：

- **中转上传**（`upload`）：文件流过本进程再进桶。一次请求搞定，小文件走它。
- **直传**（`prepare_upload` + `confirm_upload`）：后端只签凭证和事后核对，字节直接进桶。
  大文件走它，代价是要在桶上配 CORS，而且多一次往返。
- **下载**（`open_download`）永远走中转：这条接口的意义就是"下载这一步也要过权限"。

直传的安全边界只有一条：**对象 key 由后端生成、存 redis，确认时按 token 还原。** 一旦改成
收前端回传的 key，调用方就能登记任意对象。

外链有两种：公开桶存的是固定 URL，私有桶每次读的时候现签一条有时效的。所以**不要缓存
`OssView.url`**，签出来的那条两分钟就过期。
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import datetime

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow
from app.infra.oss import (
    AccessPolicy,
    ObjectStorage,
    ObjectStream,
    OssError,
    OssObjectNotFound,
    Readable,
)
from app.modules.oss.cache import OssConfigCache, PendingUpload, PendingUploadCache
from app.modules.oss.constants import (
    DIRECT_UPLOAD_TTL,
    PRESIGNED_URL_TTL,
    SYSTEM_CONFIG_IDS,
    ConfigStatus,
    HttpsFlag,
)
from app.modules.oss.exceptions import (
    BuiltinOssConfigNotDeletable,
    EmptyUploadFile,
    OssBusinessError,
    OssConfigKeyDuplicated,
    OssConfigNotFound,
    OssNotFound,
    UploadedObjectMissing,
    UploadFileTooLarge,
    UploadTicketExpired,
)
from app.modules.oss.keys import build_object_key, file_suffix
from app.modules.oss.listing import OssConfigCriteria, OssCriteria
from app.modules.oss.models import Oss, OssConfig
from app.modules.oss.repository import OssConfigRepository, OssRepository
from app.modules.oss.storage import OssStorageResolver
from app.modules.user.service import UserService

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class UploadCommand:
    """一次上传的入参。`source` 只要能按块读就行，接口层直接把 `UploadFile` 传进来。

    `size` 来自 multipart 的 Content-Length，客户端可以撒谎。它只用来在读之前挡掉明显超限的
    请求，不是安全边界 —— 真正的边界是反向代理的 body 上限。
    """

    original_name: str
    content_type: str | None
    size: int | None
    source: Readable


@dataclass(frozen=True, slots=True)
class PrepareUploadCommand:
    """签发一张直传凭证要知道的东西。

    `size` 只用来提前挡掉明显超限的请求，好让用户在传之前就知道不行。真正的边界是凭证里的
    `content-length-range`，由桶强制，客户端在这里报小了也没用。
    """

    original_name: str
    content_type: str | None
    size: int | None


@dataclass(frozen=True, slots=True)
class PresignedUploadView:
    """一张直传凭证。前端把 `fields` 原样塞进表单，`file` 放最后一个。

    `fields` 里带着对象 key（POST Policy 要求它作为表单字段发出去），所以前端**看得见**它 ——
    但改不了，key 被签进了签名里。真正的边界在确认那一步：它只认 token，不收 key。
    """

    token: str
    url: str
    fields: dict[str, str]
    max_bytes: int
    expires_in: int


@dataclass(frozen=True, slots=True)
class OssView:
    """一条文件记录的对外视图。`url` 对私有桶来说是临时的，见模块说明。"""

    id: int
    file_name: str
    original_name: str
    file_suffix: str
    url: str
    ext1: str | None
    service: str
    create_by: int | None
    create_by_name: str
    created_at: datetime | None


@dataclass(frozen=True, slots=True)
class OssConfigView:
    """一条存储配置的对外视图。

    **不带 `secret_key`**：它只在这里进出数据库，不往响应上放。RuoYi 的 SysOssConfigVo 会把
    它原样返回，于是任何能打开配置列表的人都拿得到桶的写权限。
    """

    id: int
    config_key: str
    access_key: str
    bucket_name: str
    prefix: str
    endpoint: str
    domain: str
    is_https: str
    region: str
    access_policy: str
    status: str
    ext1: str | None
    remark: str | None
    created_at: datetime | None


@dataclass(frozen=True, slots=True)
class OssConfigDraft:
    """新增和修改存储配置共用的入参。默认值和建表时的默认值一致。"""

    config_key: str
    access_key: str
    secret_key: str
    bucket_name: str
    endpoint: str
    access_policy: AccessPolicy
    prefix: str = ""
    domain: str = ""
    is_https: HttpsFlag = HttpsFlag.NO
    region: str = ""
    status: ConfigStatus = ConfigStatus.SPARE
    ext1: str | None = None
    remark: str | None = None


def _ext1(*, size: int | None, content_type: str | None) -> str:
    """`sys_oss.ext1` 里那段 JSON。

    字段名沿用 RuoYi 的 `SysOssExt`（`fileSize` / `contentType`），迁过来的数据和前端都按
    这两个名字读。这一列没有结构约束，写它的只有这里一处。
    """
    return json.dumps({"fileSize": size, "contentType": content_type}, ensure_ascii=False)


def _check_upload_request(original_name: str, size: int | None, limit: int) -> None:
    """两条上传路径（中转 / 直传）共用的入口校验。

    分开写就会漂：中转那边挡住的空文件名，直传这边放过去，最后在 `confirm` 阶段炸在拼后缀上。
    """
    if not original_name or size == 0:
        raise EmptyUploadFile
    if size is not None and size > limit:
        raise UploadFileTooLarge(size, limit)


def _view(oss: Oss, create_by_name: str) -> OssView:
    return OssView(
        id=oss.id,
        file_name=oss.file_name,
        original_name=oss.original_name,
        file_suffix=oss.file_suffix,
        url=oss.url,
        ext1=oss.ext1,
        service=oss.service,
        create_by=oss.create_by,
        create_by_name=create_by_name,
        created_at=oss.created_at,
    )


def _config_view(config: OssConfig) -> OssConfigView:
    return OssConfigView(
        id=config.id,
        config_key=config.config_key,
        access_key=config.access_key,
        bucket_name=config.bucket_name,
        prefix=config.prefix,
        endpoint=config.endpoint,
        domain=config.domain,
        is_https=config.is_https,
        region=config.region,
        access_policy=config.access_policy,
        status=config.status,
        ext1=config.ext1,
        remark=config.remark,
        created_at=config.created_at,
    )


def _apply(config: OssConfig, draft: OssConfigDraft) -> OssConfig:
    """把入参写到配置行上。新增和修改共用，漏字段的话两边会各漏各的。"""
    config.config_key = draft.config_key
    config.access_key = draft.access_key
    config.secret_key = draft.secret_key
    config.bucket_name = draft.bucket_name
    config.prefix = draft.prefix
    config.endpoint = draft.endpoint
    config.domain = draft.domain
    config.is_https = draft.is_https
    config.region = draft.region
    config.access_policy = draft.access_policy
    config.ext1 = draft.ext1
    config.remark = draft.remark
    return config


class OssService:
    def __init__(
        self,
        session: AsyncSession,
        repository: OssRepository,
        resolver: OssStorageResolver,
        users: UserService,
        pending: PendingUploadCache,
        *,
        max_upload_bytes: int,
        direct_max_bytes: int,
    ) -> None:
        self._session = session
        self._repository = repository
        self._resolver = resolver
        self._users = users
        self._pending = pending
        self._max_upload_bytes = max_upload_bytes
        self._direct_max_bytes = direct_max_bytes

    async def list_files(self, criteria: OssCriteria, page: PageWindow) -> PageResult[OssView]:
        """分页查文件。私有桶的行会带上临时访问地址。"""
        result = await self._repository.page(criteria, page)
        return PageResult(records=await self._views(result.records), total=result.total)

    async def list_by_ids(self, oss_ids: Sequence[int]) -> list[OssView]:
        """按一串 id 取文件，对应 RuoYi 的 `/listByIds`。

        不存在的 id 直接跳过，不抛 404：这条接口是别的页面拿"某条业务记录关联的几个附件"用的，
        其中一个被删了不该让整个页面打不开。
        """
        return await self._views(await self._repository.find_by_ids(oss_ids))

    async def urls_of(self, oss_ids: Collection[int]) -> dict[int, str]:
        """这批文件各自的访问地址，按文件 id 索引。

        别的模块把自己表里存的文件 id 显示成图片或链接时用它（用户头像就是），一页一次问完。
        查不到的 id 不出现在结果里：文件删了、引用它的那一行还在，那一行显示成"没有"。
        """
        if not oss_ids:
            return {}
        return {view.id: view.url for view in await self.list_by_ids(sorted(set(oss_ids)))}

    async def get(self, oss_id: int) -> OssView:
        """按 id 取一条文件记录，没有就抛 `OssNotFound`。"""
        return await self._single_view(await self._require(oss_id))

    async def upload(self, command: UploadCommand) -> OssView:
        """把文件传进默认存储并登记一条记录。一次调用一个事务。

        先传桶再写库：反过来的话，上传失败会留下一条指向不存在文件的记录，而那条记录是能被
        列出来、点开来、然后 404 的。现在的失败形态是桶里多一个没人引用的对象，只占空间。
        """
        _check_upload_request(command.original_name, command.size, self._max_upload_bytes)

        storage = await self._resolver.default()
        suffix = file_suffix(command.original_name)
        key = build_object_key(prefix=storage.config.prefix, suffix=suffix)

        await storage.upload(command.source, key=key, content_type=command.content_type)

        oss = Oss(
            file_name=key,
            original_name=command.original_name,
            file_suffix=suffix,
            url=storage.config.public_url(key),
            ext1=_ext1(size=command.size, content_type=command.content_type),
            service=storage.config.config_key,
        )
        await self._repository.add(oss)
        await self._session.commit()
        # 回读一次才有 created_at：它是数据库的 CURRENT_TIMESTAMP，MySQL 又不支持
        # INSERT ... RETURNING，写完这一列在实例上仍是空的。
        await self._session.refresh(oss)

        logger.info("文件已上传", oss_id=oss.id, object_key=key, service=oss.service)
        return await self._single_view(oss)

    async def prepare_upload(self, command: PrepareUploadCommand) -> PresignedUploadView:
        """签发一张直传凭证，让前端把文件直接送进桶。不写库，不碰桶。

        对象 key 在这里就定下来并存进 redis，确认那一步只认 token。**绝对不能改成收前端回传
        的 key** —— 那等于让调用方指定一个对象去登记，包括别的租户已经传好的那些。
        """
        _check_upload_request(command.original_name, command.size, self._direct_max_bytes)

        storage = await self._resolver.default()
        suffix = file_suffix(command.original_name)
        object_key = build_object_key(prefix=storage.config.prefix, suffix=suffix)
        signed = await storage.presigned_post(
            object_key,
            max_bytes=self._direct_max_bytes,
            content_type=command.content_type,
            expires=DIRECT_UPLOAD_TTL,
        )

        token = uuid.uuid4().hex
        await self._pending.put(
            token,
            PendingUpload(
                object_key=object_key,
                config_key=storage.config.config_key,
                original_name=command.original_name,
                content_type=command.content_type,
            ),
        )

        logger.info("已签发直传凭证", object_key=object_key, service=storage.config.config_key)
        return PresignedUploadView(
            token=token,
            url=signed.url,
            fields=signed.fields,
            max_bytes=self._direct_max_bytes,
            expires_in=int(DIRECT_UPLOAD_TTL.total_seconds()),
        )

    async def confirm_upload(self, token: str) -> OssView:
        """前端传完之后登记一条记录。一次调用一个事务。

        先问桶再写库，和中转那条路一个道理：桶里没有就不登记，否则列出来的是一条点开 404 的
        死链。大小和类型取桶报的实际值，不取客户端在签发时说的 —— 那两个数只用来提前挡明显
        超限的请求，桶才是唯一权威。
        """
        pending = await self._pending.take(token)
        if pending is None:
            raise UploadTicketExpired

        storage = await self._resolver.of(pending.config_key)
        try:
            stat = await storage.stat(pending.object_key)
        except OssObjectNotFound as error:
            raise UploadedObjectMissing(pending.object_key) from error

        oss = Oss(
            file_name=pending.object_key,
            original_name=pending.original_name,
            file_suffix=file_suffix(pending.original_name),
            url=storage.config.public_url(pending.object_key),
            ext1=_ext1(
                size=stat.content_length,
                content_type=stat.content_type or pending.content_type,
            ),
            service=storage.config.config_key,
        )
        await self._repository.add(oss)
        await self._session.commit()
        await self._session.refresh(oss)

        logger.info(
            "直传文件已登记",
            oss_id=oss.id,
            object_key=pending.object_key,
            size=stat.content_length,
            service=oss.service,
        )
        return await self._single_view(oss)

    async def open_download(self, oss_id: int) -> tuple[OssView, ObjectStream]:
        """打开一个文件往外读。调用方必须把流消费完，见 `ObjectStream`。

        不重定向到预签名地址，走服务器中转：这条接口的意义就是"下载这一步也要过权限"，
        重定向出去之后那条链接在有效期内谁拿到谁都能下。
        """
        oss = await self._require(oss_id)
        storage = await self._resolver.of(oss.service)
        # 上传人留空：下载响应只用得到原始文件名，为每次下载多查一次用户表不值
        return _view(oss, ""), await storage.open(oss.file_name)

    async def delete(self, oss_ids: Sequence[int]) -> None:
        """删一批文件，桶里和库里都删。一次调用一个事务。

        先删桶里的对象，全删完了才删记录：反过来的话，记录没了而对象还在，那些对象再也没人
        找得到（key 只存在记录里），只能靠人去桶里翻。有一个对象删不掉就整批中止，已经删掉的
        那几个对应的记录还在，重新点一次删除能继续 —— S3 删一个不存在的 key 返回成功。

        RuoYi 会把不存在的 id 静默跳过，这里抛 404：批量删是从列表页勾出来的，勾中的文件已经
        不在库里说明这一页的数据过期了，静默成功会让操作者以为自己删掉了别的东西。
        """
        rows = await self._repository.find_by_ids(oss_ids)
        found = {row.id for row in rows}
        missing = [oss_id for oss_id in oss_ids if oss_id not in found]
        if missing:
            raise OssNotFound(missing[0])

        for row in rows:
            storage = await self._resolver.of(row.service)
            await storage.delete(row.file_name)

        await self._repository.delete_by_ids(oss_ids)
        await self._session.commit()
        logger.info("文件已删除", oss_ids=list(oss_ids))

    async def _require(self, oss_id: int) -> Oss:
        oss = await self._repository.find_by_id(oss_id)
        if oss is None:
            raise OssNotFound(oss_id)
        return oss

    async def _views(self, rows: Collection[Oss]) -> list[OssView]:
        """一次把上传人账号名和这一页用到的存储都查齐，不逐行去问。"""
        names = await self._users.usernames_of(
            {row.create_by for row in rows if row.create_by is not None}
        )
        storages = await self._storages_of({row.service for row in rows})
        return [
            await self._with_access_url(
                _view(row, names.get(row.create_by, "") if row.create_by is not None else ""),
                storages.get(row.service),
            )
            for row in rows
        ]

    async def _single_view(self, oss: Oss) -> OssView:
        return (await self._views([oss]))[0]

    async def _storages_of(self, config_keys: set[str]) -> dict[str, ObjectStorage]:
        """把这一页用到的存储按配置名解析齐，一个配置名只解析一次。

        逐行解析的话，一页 10 条就是 10 次顺序的 redis 往返 —— 配置命中的是缓存，不会多查库，
        但往返次数跟着页长走。

        解析不出来的不进结果，坏掉的那份配置只影响引用它的那几行。
        """
        storages: dict[str, ObjectStorage] = {}
        for config_key in config_keys:
            try:
                storages[config_key] = await self._resolver.of(config_key)
            except (OssBusinessError, OssError):
                logger.warning("解析存储配置失败", service=config_key, exc_info=True)
        return storages

    async def _with_access_url(self, view: OssView, storage: ObjectStorage | None) -> OssView:
        """私有桶的文件把外链换成有时效的临时地址，对应 RuoYi 的 `matchingUrl`。

        换不成就原样返回库里存的 URL。配置被删、桶连不上都会走到这里，而这属于旁路：一条外链
        签不出来不该让整个列表页 500，用户看到的是一个点不开的链接，比一个打不开的页面强。
        """
        if storage is None or storage.config.access_policy is not AccessPolicy.PRIVATE:
            return view
        try:
            url = await storage.presigned_get_url(view.file_name, expires=PRESIGNED_URL_TTL)
        except OssError:
            logger.warning(
                "生成文件访问地址失败", oss_id=view.id, service=view.service, exc_info=True
            )
            return view
        return replace(view, url=url)


class OssConfigService:
    def __init__(
        self,
        session: AsyncSession,
        repository: OssConfigRepository,
        cache: OssConfigCache,
    ) -> None:
        self._session = session
        self._repository = repository
        self._cache = cache

    async def list_configs(
        self, criteria: OssConfigCriteria, page: PageWindow
    ) -> PageResult[OssConfigView]:
        """分页查存储配置。"""
        result = await self._repository.page(criteria, page)
        return result.map(_config_view)

    async def get(self, config_id: int) -> OssConfigView:
        """按 id 取一条配置，没有就抛 `OssConfigNotFound`。"""
        return _config_view(await self._require(config_id))

    async def create(self, draft: OssConfigDraft) -> OssConfigView:
        """新增配置。一次调用一个事务。标成默认的话，原来那条默认自动让位。"""
        await self._ensure_unique(draft.config_key, exclude_id=None)
        config = _apply(OssConfig(), draft)
        config.status = ConfigStatus.SPARE

        await self._repository.add(config)
        if draft.status is ConfigStatus.DEFAULT:
            await self._repository.mark_default(config.id)
        await self._session.commit()
        await self._session.refresh(config)
        await self._evict(config.config_key)
        return _config_view(config)

    async def update(self, config_id: int, draft: OssConfigDraft) -> OssConfigView:
        """修改配置。一次调用一个事务。

        先拿一份没进会话的副本去查重，过了再写回那一行：直接改实体的话，查重语句触发的
        autoflush 会先把改动刷进库，查重看到的就是改完之后的样子。
        """
        config = await self._require(config_id)
        previous = config.config_key
        await self._ensure_unique(draft.config_key, exclude_id=config_id)

        _apply(config, draft)
        if draft.status is ConfigStatus.DEFAULT:
            await self._repository.mark_default(config_id)
        await self._session.commit()
        await self._session.refresh(config)
        # 改了配置名的话新旧两个都失效：旧的指向已经不存在的配置。改了桶或密钥时同样要失效，
        # 否则下一次上传还会用缓存里那份旧配置，传进旧桶。
        await self._evict(previous, draft.config_key)
        return _config_view(config)

    async def change_status(self, config_id: int, status: ConfigStatus) -> OssConfigView:
        """设为默认配置，或者取消它的默认。一次调用一个事务。

        设为默认时同一租户下原来那条自动让位，两步在同一个事务里，见 `mark_default`。

        取消默认这一步允许把最后一条默认也取消掉，那之后所有上传都会抛
        `DefaultOssConfigMissing`（500 加固定文案）。不在这里拦是因为拦了也只是把问题换个
        地方：真正想换默认配置的人，做的是"把另一条设为默认"，那条路径本来就不经过这里。
        """
        config = await self._require(config_id)
        if status is ConfigStatus.DEFAULT:
            await self._repository.mark_default(config_id)
        else:
            config.status = ConfigStatus.SPARE
        await self._session.commit()
        await self._session.refresh(config)
        await self._evict(config.config_key)
        return _config_view(config)

    async def delete(self, config_ids: Sequence[int]) -> None:
        """删一批配置。一次调用一个事务，有一条过不了就整批都不删。"""
        configs = await self._repository.find_by_ids(config_ids)
        found = {config.id for config in configs}
        missing = [config_id for config_id in config_ids if config_id not in found]
        if missing:
            raise OssConfigNotFound(missing[0])

        for config in configs:
            if config.id in SYSTEM_CONFIG_IDS:
                raise BuiltinOssConfigNotDeletable(config.id)

        await self._repository.delete_by_ids(config_ids)
        await self._session.commit()
        await self._evict(*(config.config_key for config in configs))

    async def _require(self, config_id: int) -> OssConfig:
        config = await self._repository.find_by_id(config_id)
        if config is None:
            raise OssConfigNotFound(config_id)
        return config

    async def _ensure_unique(self, config_key: str, *, exclude_id: int | None) -> None:
        if await self._repository.exists_key(config_key=config_key, exclude_id=exclude_id):
            raise OssConfigKeyDuplicated(config_key)

    async def _evict(self, *config_keys: str) -> None:
        """让改动过的配置和"哪条是默认"一起失效。

        默认那条无条件清：这次改动可能刚好把默认从一条挪到了另一条，而缓存里存的是配置名，
        光看改了哪几个名字判断不出来。清掉的代价是下一次上传多查一次库。
        """
        await self._cache.evict(*config_keys)
        await self._cache.evict_default_key()
