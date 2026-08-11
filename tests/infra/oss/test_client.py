"""真的 S3 客户端建出来之后，签名地址长什么样。

不需要桶：`generate_presigned_url` 是纯本地计算，一个字节都不发。这是这个客户端在离线环境下
能验证的全部 —— 上传下载那几条要连真的 MinIO，属于集成测试。
"""

from __future__ import annotations

import base64
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import timedelta
from urllib.parse import urlsplit

import aioboto3
import pytest

from app.infra.oss import AccessPolicy, S3ObjectStorage, StorageConfig
from app.infra.oss import client as client_module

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


async def test_the_upload_ticket_carries_the_fields_the_bucket_will_check(
    storage_of: StorageBuilder,
) -> None:
    """签名把 key 和大小上限都绑住了：前端改任何一个，桶都会拒。

    `policy` 是 base64 过的 JSON，解出来才看得到 content-length-range —— 桶按它拒收超大的
    请求，这是选 POST Policy 而不是预签名 PUT 的唯一理由。
    """
    storage = await storage_of(a_config())

    ticket = await storage.presigned_post(
        "a/b.png", max_bytes=2048, content_type="image/png", expires=timedelta(seconds=600)
    )

    assert ticket.fields["key"] == "a/b.png"
    assert ticket.fields["Content-Type"] == "image/png"
    policy = json.loads(base64.b64decode(ticket.fields["policy"]))
    assert ["content-length-range", 1, 2048] in policy["conditions"]


async def test_a_ticket_without_a_content_type_does_not_pin_one(
    storage_of: StorageBuilder,
) -> None:
    """签进去就必须原样发回来。浏览器认不出类型时别签，否则前端怎么发都是 SignatureDoesNotMatch。"""
    storage = await storage_of(a_config())

    ticket = await storage.presigned_post(
        "a/b.bin", max_bytes=2048, content_type=None, expires=timedelta(seconds=600)
    )

    assert "Content-Type" not in ticket.fields


async def test_all_clients_come_from_one_session(
    storage_of: StorageBuilder, monkeypatch: pytest.MonkeyPatch
) -> None:
    """一个客户端一个 Session 的话，那份几 MB 的接口描述会被各存一份，16 个就是 190MB。

    第二份配置带自定义域名，一次 connect 里建两个客户端，连它们也必须共用同一个 Session。
    """
    real_session = aioboto3.Session
    created: list[aioboto3.Session] = []

    def counting_session() -> aioboto3.Session:
        session = real_session()
        created.append(session)
        return session

    monkeypatch.setattr(client_module, "_session", None)
    monkeypatch.setattr(aioboto3, "Session", counting_session)

    await storage_of(a_config())
    await storage_of(a_config(config_key="cdn", domain="cdn.example.com"))

    assert len(created) == 1
