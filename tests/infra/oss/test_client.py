"""真的 S3 客户端建出来之后，签名地址长什么样。

不需要桶：`generate_presigned_url` 是纯本地计算，一个请求都不发。它是这个客户端里唯一能在
离线环境下端到端验证的部分，而寻址方式选错正好在这里看得出来 —— 上传下载那几条要连真的
MinIO，属于集成测试。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import timedelta
from urllib.parse import urlsplit

import pytest

from app.infra.oss import AccessPolicy, S3ObjectStorage, StorageConfig

# 收一份配置，还一个已经建好的客户端。
StorageBuilder = Callable[[StorageConfig], Awaitable[S3ObjectStorage]]


def a_config(**overrides: object) -> StorageConfig:
    fields: dict[str, object] = {
        "config_key": "minio",
        "endpoint": "127.0.0.1:9000",
        "access_key": "skroc",
        "secret_key": "skroc123",
        "bucket_name": "skroc",
        "access_policy": AccessPolicy.PRIVATE,
    }
    fields.update(overrides)
    return StorageConfig(**fields)  # type: ignore[arg-type]


@pytest.fixture
async def storage_of() -> AsyncIterator[StorageBuilder]:
    """建一个客户端，用例结束时关掉。"""
    opened: list[S3ObjectStorage] = []

    async def build(config: StorageConfig) -> S3ObjectStorage:
        storage = await S3ObjectStorage.connect(config)
        opened.append(storage)
        return storage

    yield build

    for storage in opened:
        await storage.aclose()


async def test_a_self_hosted_bucket_is_signed_path_style(storage_of: StorageBuilder) -> None:
    storage = await storage_of(a_config())

    url = urlsplit(await storage.presigned_get_url("a/b.png", expires=timedelta(seconds=120)))

    assert url.netloc == "127.0.0.1:9000"
    assert url.path == "/skroc/a/b.png"


async def test_a_cloud_bucket_is_signed_virtual_host_style(storage_of: StorageBuilder) -> None:
    storage = await storage_of(
        a_config(endpoint="oss-cn-beijing.aliyuncs.com", region="cn-beijing", is_https=True)
    )

    url = urlsplit(await storage.presigned_get_url("a/b.png", expires=timedelta(seconds=120)))

    assert url.scheme == "https"
    assert url.netloc == "skroc.oss-cn-beijing.aliyuncs.com"
    assert url.path == "/a/b.png"


async def test_the_signature_lands_on_the_custom_domain(storage_of: StorageBuilder) -> None:
    """签在真实 endpoint 上的话，链接换成域名一用就是 SignatureDoesNotMatch。"""
    storage = await storage_of(a_config(domain="cdn.example.com"))

    url = urlsplit(await storage.presigned_get_url("a/b.png", expires=timedelta(seconds=120)))

    assert url.netloc == "cdn.example.com"


async def test_the_expiry_goes_into_the_signed_url(storage_of: StorageBuilder) -> None:
    storage = await storage_of(a_config())

    url = await storage.presigned_get_url("a/b.png", expires=timedelta(seconds=120))

    assert "X-Amz-Expires=120" in url
