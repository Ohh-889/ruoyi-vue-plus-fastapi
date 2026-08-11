"""对着 S3 协议说话的对象存储客户端。

只有这一个实现，因为阿里云 OSS、腾讯云 COS、七牛、华为 OBS、MinIO 全都兼容 S3 协议 ——
换服务商是换一行配置，不是换一个适配器。`ObjectStorage` 这个 Protocol 存在的理由是测试：
用例侧只认它，测试里塞一个内存实现就不用连真的桶。

**这里不生成对象 key，也不碰数据库。** key 长什么样是业务决定的（要不要按租户、按日期分目录），
所以由 `app/modules/oss/keys.py` 生成后传进来。

大文件走的是 `upload_fileobj`：它按块读，超过阈值自动转多段上传。传进来的对象只要有
`read(n)` 就行，starlette 的 `UploadFile` 正好满足 —— 整个上传路径没有哪一步会把文件全读
进内存。**不要**改成 `await file.read()` 再 `put_object`，那样一个大文件就能打爆进程。

再大的文件走 `presigned_post`：前端拿凭证把字节直接送进桶，本进程只签名和事后核对
（`stat`）。这条路的字节量和本进程无关，代价是要配 CORS，见 `modules/oss/README.md`。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Protocol

import aioboto3
import structlog

# 用 aiobotocore 的 Config 而不是 botocore 那个父类：aioboto3 的客户端只认这个，
# 参数和行为完全一样，多出来的是 aiohttp 连接器那几项。
from aiobotocore.config import AioConfig
from botocore.exceptions import BotoCoreError, ClientError

from app.infra.oss.config import StorageConfig
from app.infra.oss.exceptions import OssConfigError, OssObjectNotFound, OssTransferError

logger = structlog.get_logger(__name__)

# 下行分块大小。8KB 太碎、系统调用多，1MB 在慢客户端上会让内存占用跟着并发数走。
_DOWNLOAD_CHUNK_SIZE = 64 * 1024

# 这些错误码说明配置或权限不对，重试没用。其余的 4xx 也归到这一类（见 `_translate`），
# 因为客户端能改的只有请求本身，而请求是我们自己拼的。
_CONFIG_ERROR_CODES = frozenset(
    {
        "AccessDenied",
        "InvalidAccessKeyId",
        "SignatureDoesNotMatch",
        "NoSuchBucket",
        "AllAccessDisabled",
        "AccountProblem",
    }
)

# 对象不在桶里。库里有记录但桶里没有，多半是有人绕过后台直接删了文件。
_NOT_FOUND_CODES = frozenset({"NoSuchKey", "404", "NotFound"})

_session: aioboto3.Session | None = None


def _shared_session() -> aioboto3.Session:
    """全进程共用的 Session。所有客户端都从它建。

    botocore 把 S3 的接口描述（一个几 MB 的 JSON）缓存在 Session 上。每个客户端配一份自己的
    Session，这份描述就被解析一遍各存一份：实测 16 个客户端占 194MB，其中约 165MB 是同一份
    JSON 的副本；共用之后是 23MB，建一个客户端的耗时也从 36ms 降到 1ms。

    共用它不会串配置：`_new_client` 每次都显式传 ak/sk，Session 那条"环境变量 → 配置文件 →
    IAM 角色"的凭证链根本不参与，事件钩子也是每个客户端各一份拷贝。代价是以后真要改成用
    IAM 角色时，凭证会被缓存住，轮换了不自动更新。

    **Session 不是线程安全的，危险的只有 `session.client(...)` 那一刻。** 现在所有创建都在
    `factory.py` 的锁里串行发生，别绕过工厂直接 `connect()`，也别把创建放进线程池。
    """
    global _session
    if _session is None:  # 惰性创建，避免 import 期副作用
        _session = aioboto3.Session()
    return _session


class Readable(Protocol):
    """能按块读出字节的东西。starlette 的 `UploadFile` 和 aiofiles 的文件对象都满足。"""

    async def read(self, size: int = -1) -> bytes: ...


@dataclass(slots=True)
class ObjectStream:
    """一个正在下行的对象。

    `chunks` 只能消费一次，且必须消费完或关闭，否则底下那条连接不会还给连接池。交给
    `StreamingResponse` 就行，它会走完。
    """

    content_length: int | None
    content_type: str | None
    chunks: AsyncIterator[bytes]


@dataclass(slots=True)
class PresignedPost:
    """一张限时的上传凭证，给前端直传用。

    `fields` 要**原样**塞进 multipart 表单，而且 `file` 必须是最后一个字段 —— S3 按顺序解析，
    在 `file` 之后出现的字段一律被忽略，签名于是对不上。里面已经包含了 `key`，前端不能改，
    改了签名就废。
    """

    url: str
    fields: dict[str, str]


@dataclass(slots=True)
class ObjectStat:
    """桶里那个对象的实际情况。用来核对客户端报上来的大小。"""

    content_length: int
    content_type: str | None


class ObjectStorage(Protocol):
    """用例侧看到的对象存储能力。"""

    @property
    def config(self) -> StorageConfig: ...

    async def upload(
        self, source: Readable, *, key: str, content_type: str | None = None
    ) -> None: ...

    async def open(self, key: str) -> ObjectStream: ...

    async def delete(self, key: str) -> None: ...

    async def presigned_get_url(self, key: str, *, expires: timedelta) -> str: ...

    async def presigned_post(
        self, key: str, *, max_bytes: int, content_type: str | None, expires: timedelta
    ) -> PresignedPost: ...

    async def stat(self, key: str) -> ObjectStat: ...

    async def aclose(self) -> None: ...


def _translate(error: Exception, *, action: str, key: str) -> Exception:
    """把 SDK 的异常翻译成设施自己的三类。

    翻译而不是原样抛：botocore 的异常里带着 endpoint、桶名和签名细节，直接冒到异常处理器
    会进响应体。分类的依据是重试有没有用，见 `exceptions.py`。
    """
    if isinstance(error, ClientError):
        response = error.response
        code = str(response.get("Error", {}).get("Code", ""))
        status = int(response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0))
        if code in _NOT_FOUND_CODES:
            return OssObjectNotFound(f"对象不存在：{key}")
        if code in _CONFIG_ERROR_CODES or 400 <= status < 500:
            return OssConfigError(f"{action}失败，请检查对象存储配置：{code or status}")
        return OssTransferError(f"{action}失败，对象存储返回 {code or status}")
    if isinstance(error, BotoCoreError):
        # 连不上、超时、DNS 解析不了都落在这里。
        return OssTransferError(f"{action}失败：{type(error).__name__}")
    return error


class S3ObjectStorage:
    """一个桶的客户端。由 `factory.py` 创建和缓存，不要自己 new。

    握着两个 SDK 客户端：一个连真实 endpoint 干活，一个签预签名 URL。配了自定义域名时
    两个地址不一样 —— 签名必须签在客户端最终访问的那个域名上，否则签出来的链接一用就是
    `SignatureDoesNotMatch`。两个地址相同时只建一个，共用。
    """

    def __init__(
        self,
        config: StorageConfig,
        client: Any,
        presigner: Any,
        stack: AsyncExitStack,
    ) -> None:
        self._config = config
        self._client = client
        self._presigner = presigner
        self._stack = stack

    @classmethod
    async def connect(cls, config: StorageConfig) -> S3ObjectStorage:
        """建连接池。**不会**真的发请求，所以配置错要等第一次上传下载才暴露。"""
        session = _shared_session()
        stack = AsyncExitStack()
        try:
            client = await stack.enter_async_context(cls._new_client(session, config))
            presigner = client
            if config.presign_endpoint_url != config.endpoint_url:
                presigner = await stack.enter_async_context(
                    cls._new_client(session, config, endpoint_url=config.presign_endpoint_url)
                )
        except Exception:
            await stack.aclose()
            raise
        return cls(config, client, presigner, stack)

    @staticmethod
    def _new_client(
        session: aioboto3.Session, config: StorageConfig, *, endpoint_url: str | None = None
    ) -> Any:
        return session.client(
            "s3",
            endpoint_url=endpoint_url or config.endpoint_url,
            region_name=config.signing_region,
            aws_access_key_id=config.access_key,
            aws_secret_access_key=config.secret_key,
            config=AioConfig(
                signature_version="s3v4",
                s3={"addressing_style": "path" if config.path_style else "virtual"},
                connect_timeout=10,
                read_timeout=60,
                # SDK 自己重试三次瞬时故障。再多就会把一次上传的等待时间拖到分钟级，
                # 而调用方还在同步等着响应。
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )

    @property
    def config(self) -> StorageConfig:
        return self._config

    async def upload(self, source: Readable, *, key: str, content_type: str | None = None) -> None:
        """把一个可读对象上传成指定的 key。同名 key 会被覆盖。"""
        extra: dict[str, Any] = {"ContentType": content_type} if content_type else {}
        try:
            await self._client.upload_fileobj(
                source, self._config.bucket_name, key, ExtraArgs=extra
            )
        except Exception as error:
            raise _translate(error, action="上传文件", key=key) from error

    async def open(self, key: str) -> ObjectStream:
        """打开一个对象往外读。调用方必须把 `chunks` 消费完。"""
        try:
            response = await self._client.get_object(Bucket=self._config.bucket_name, Key=key)
        except Exception as error:
            raise _translate(error, action="下载文件", key=key) from error

        body = response["Body"]

        async def chunks() -> AsyncIterator[bytes]:
            try:
                while chunk := await body.read(_DOWNLOAD_CHUNK_SIZE):
                    yield chunk
            finally:
                # 客户端中途断开时这里会被 GeneratorExit 打断，连接必须还回去，
                # 否则连接池会被慢慢耗光，症状是几天后上传开始超时。
                body.close()

        return ObjectStream(
            content_length=response.get("ContentLength"),
            content_type=response.get("ContentType"),
            chunks=chunks(),
        )

    async def delete(self, key: str) -> None:
        """删一个对象。key 不存在时 S3 也返回成功，这是协议本身的语义。"""
        try:
            await self._client.delete_object(Bucket=self._config.bucket_name, Key=key)
        except Exception as error:
            raise _translate(error, action="删除文件", key=key) from error

    async def presigned_get_url(self, key: str, *, expires: timedelta) -> str:
        """签一条有时效的下载地址。纯本地计算，不发请求，所以私有桶列表页逐行签不算慢。"""
        try:
            return await self._presigner.generate_presigned_url(
                "get_object",
                Params={"Bucket": self._config.bucket_name, "Key": key},
                ExpiresIn=int(expires.total_seconds()),
            )
        except Exception as error:
            raise _translate(error, action="生成访问地址", key=key) from error

    async def presigned_post(
        self, key: str, *, max_bytes: int, content_type: str | None, expires: timedelta
    ) -> PresignedPost:
        """签一张直传凭证：前端拿它把文件直接 POST 进桶，字节不经过本进程。

        用 POST Policy 而不是预签名 PUT，就为了 `content-length-range` 这一条 —— 它由桶强制，
        超限的请求在桶那边就被拒了。预签名 PUT 没有等价物，大小只能等文件传完再检查，那时
        带宽已经花掉了，而恶意客户端可以拿一张凭证往桶里灌任意数据。

        `expires` 管的是**发起**上传的期限，不是传完的期限：请求一旦被桶接收，传多久都行。
        所以这个值不用跟着文件大小放大。
        """
        conditions: list[object] = [["content-length-range", 1, max_bytes]]
        fields: dict[str, str] = {}
        if content_type:
            # 签进条件里就必须原样发回来，所以同时放进 fields 让前端照抄，不要它自己拼
            fields["Content-Type"] = content_type
            conditions.append({"Content-Type": content_type})

        try:
            signed = await self._presigner.generate_presigned_post(
                self._config.bucket_name,
                key,
                Fields=fields,
                Conditions=conditions,
                ExpiresIn=int(expires.total_seconds()),
            )
        except Exception as error:
            raise _translate(error, action="生成上传凭证", key=key) from error

        return PresignedPost(url=signed["url"], fields=dict(signed["fields"]))

    async def stat(self, key: str) -> ObjectStat:
        """问桶要这个对象的实际大小和类型。对象不在时抛 `OssObjectNotFound`。

        一次轻量往返，不下载内容。直传确认那一步靠它核对客户端报的大小 —— 桶说了才算。
        """
        try:
            response = await self._client.head_object(Bucket=self._config.bucket_name, Key=key)
        except Exception as error:
            raise _translate(error, action="读取文件信息", key=key) from error

        return ObjectStat(
            content_length=int(response.get("ContentLength", 0)),
            content_type=response.get("ContentType"),
        )

    async def aclose(self) -> None:
        await self._stack.aclose()
