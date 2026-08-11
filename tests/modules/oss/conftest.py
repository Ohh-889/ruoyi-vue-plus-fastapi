"""oss 模块测试用的 fixture 和构造函数。

存储用内存替身，不连真的桶：要测的是"什么时候传、传成什么 key、失败了怎么办"，一个真的
MinIO 只会让这些用例变慢变脆。替身走的是和 S3 客户端同一个 `ObjectStorage` 协议，而且是
通过真的 `StorageFactory` 建出来的 —— 客户端复用那段逻辑因此也被测到。

缓存接的是 fakeredis 而不是替身：命中、失效这几条是靠真的进出 redis 才成立的。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from fakeredis import FakeAsyncRedis, FakeServer
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base
from app.infra.oss import (
    AccessPolicy,
    ObjectStat,
    ObjectStorage,
    ObjectStream,
    OssObjectNotFound,
    PresignedPost,
    Readable,
    StorageConfig,
    StorageFactory,
)
from app.modules.dept.repository import DeptRepository
from app.modules.dept.service import DeptService
from app.modules.oss.cache import OssConfigCache, PendingUploadCache
from app.modules.oss.constants import ConfigStatus, HttpsFlag
from app.modules.oss.models import Oss, OssConfig
from app.modules.oss.repository import OssConfigRepository, OssRepository
from app.modules.oss.service import OssConfigService, OssService
from app.modules.oss.storage import OssStorageResolver
from app.modules.user.directory import UserDirectory
from app.modules.user.models import User
from app.modules.user.repository import UserRepository
from app.modules.user.service import UserService
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis

MAX_UPLOAD_BYTES = 1024
# 直传的上限单独一份，故意比中转那条大，用来验证两条路各按各的限额卡
MAX_DIRECT_BYTES = 8192


class FakeStorage:
    """内存里的桶。key → 内容，外加一份调用记录给断言用。"""

    def __init__(self, config: StorageConfig) -> None:
        self.config = config
        self.objects: dict[str, bytes] = {}
        self.content_types: dict[str, str | None] = {}
        self.deleted: list[str] = []
        self.presigned: list[tuple[str, int, int]] = []
        self.closed = False

    async def upload(self, source: Readable, *, key: str, content_type: str | None = None) -> None:
        chunks: list[bytes] = []
        while chunk := await source.read(64):
            chunks.append(chunk)
        self.objects[key] = b"".join(chunks)
        self.content_types[key] = content_type

    async def open(self, key: str) -> ObjectStream:
        if key not in self.objects:
            raise OssObjectNotFound(key)
        data = self.objects[key]

        async def chunks() -> AsyncIterator[bytes]:
            yield data

        return ObjectStream(
            content_length=len(data), content_type=self.content_types[key], chunks=chunks()
        )

    async def delete(self, key: str) -> None:
        self.deleted.append(key)
        self.objects.pop(key, None)

    async def presigned_get_url(self, key: str, *, expires: timedelta) -> str:
        return f"https://signed.example.com/{key}?expires={int(expires.total_seconds())}"

    async def presigned_post(
        self, key: str, *, max_bytes: int, content_type: str | None, expires: timedelta
    ) -> PresignedPost:
        # 形状照着真实 POST Policy 摆：key 在 fields 里，前端要原样发回去
        fields = {"key": key, "policy": "fake-policy", "x-amz-signature": "fake-signature"}
        if content_type:
            fields["Content-Type"] = content_type
        self.presigned.append((key, max_bytes, int(expires.total_seconds())))
        return PresignedPost(
            url=f"https://bucket.example.com/{self.config.bucket_name}", fields=fields
        )

    async def stat(self, key: str) -> ObjectStat:
        if key not in self.objects:
            raise OssObjectNotFound(key)
        return ObjectStat(
            content_length=len(self.objects[key]), content_type=self.content_types[key]
        )

    async def aclose(self) -> None:
        self.closed = True

    def receive(self, key: str, data: bytes, content_type: str | None = None) -> None:
        """站前端直传的位置：绕过 upload() 把字节直接放进桶。"""
        self.objects[key] = data
        self.content_types[key] = content_type


class RecordingConnector:
    """记下每次真的建了客户端。工厂命中缓存时不会走到这里。"""

    def __init__(self) -> None:
        self.built: list[StorageConfig] = []
        self.storages: list[FakeStorage] = []

    async def __call__(self, config: StorageConfig) -> ObjectStorage:
        self.built.append(config)
        storage = FakeStorage(config)
        self.storages.append(storage)
        return storage


class BytesSource:
    """一段字节，按块读。站 `UploadFile` 的位置。"""

    def __init__(self, data: bytes) -> None:
        self._buffer = memoryview(data)
        self._offset = 0

    async def read(self, size: int = -1) -> bytes:
        end = len(self._buffer) if size < 0 else min(self._offset + size, len(self._buffer))
        chunk = bytes(self._buffer[self._offset : end])
        self._offset = end
        return chunk


@pytest.fixture
def server() -> FakeServer:
    return FakeServer()


@pytest.fixture
async def redis(server: FakeServer) -> AsyncIterator[FakePrefixedRedis]:
    client = FakePrefixedRedis(server=server, key_prefix=PREFIX, decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
async def raw(server: FakeServer) -> AsyncIterator[FakeAsyncRedis]:
    """连同一个 fakeredis 的裸客户端，用来断言真实落库的 key。"""
    client = FakeAsyncRedis(server=server, decode_responses=True)
    yield client
    await client.aclose()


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
def connector() -> RecordingConnector:
    return RecordingConnector()


@pytest.fixture
def factory(connector: RecordingConnector) -> StorageFactory:
    return StorageFactory(connector=connector)


@pytest.fixture
def cache(redis: FakePrefixedRedis) -> OssConfigCache:
    return OssConfigCache(redis)


@pytest.fixture
def resolver(
    session: AsyncSession, cache: OssConfigCache, factory: StorageFactory
) -> OssStorageResolver:
    return OssStorageResolver(OssConfigRepository(session), cache, factory)


@pytest.fixture
def service(
    session: AsyncSession, resolver: OssStorageResolver, redis: FakePrefixedRedis
) -> OssService:
    """接的是真实的 UserService：上传人 id 换账号名那一步要真的查库。"""
    depts = DeptService(DeptRepository(session), UserDirectory(UserRepository(session)))
    users = UserService(session, UserRepository(session), depts)
    return OssService(
        session,
        OssRepository(session),
        resolver,
        users,
        PendingUploadCache(redis),
        max_upload_bytes=MAX_UPLOAD_BYTES,
        direct_max_bytes=MAX_DIRECT_BYTES,
    )


@pytest.fixture
def config_service(session: AsyncSession, cache: OssConfigCache) -> OssConfigService:
    return OssConfigService(session, OssConfigRepository(session), cache)


def an_oss_config(
    config_id: int,
    *,
    config_key: str = "minio",
    bucket_name: str = "skroc",
    endpoint: str = "127.0.0.1:9000",
    prefix: str = "",
    access_policy: AccessPolicy = AccessPolicy.PUBLIC,
    status: ConfigStatus = ConfigStatus.DEFAULT,
) -> OssConfig:
    return OssConfig(
        id=config_id,
        tenant_id=DEFAULT_TENANT_ID,
        config_key=config_key,
        access_key="skroc",
        secret_key="skroc123",
        bucket_name=bucket_name,
        prefix=prefix,
        endpoint=endpoint,
        domain="",
        is_https=HttpsFlag.NO,
        region="",
        access_policy=access_policy,
        status=status,
        ext1="",
        remark=None,
    )


def a_user(user_id: int, username: str) -> User:
    """上传人。列表要把审计列上的 create_by 显示成这个账号名。"""
    return User(id=user_id, tenant_id=DEFAULT_TENANT_ID, username=username, del_flag="0")


def an_oss(
    oss_id: int,
    *,
    file_name: str = "2026/08/10/abc123.png",
    original_name: str = "头像.png",
    service_key: str = "minio",
    create_by: int | None = None,
) -> Oss:
    return Oss(
        id=oss_id,
        tenant_id=DEFAULT_TENANT_ID,
        file_name=file_name,
        original_name=original_name,
        file_suffix=".png",
        url=f"http://127.0.0.1:9000/skroc/{file_name}",
        ext1=None,
        service=service_key,
        create_by=create_by,
    )


async def store(session: AsyncSession, *rows: object) -> None:
    session.add_all(rows)
    await session.commit()
