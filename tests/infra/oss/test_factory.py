"""客户端复用：什么时候命中缓存、什么时候重建、关的时候关不关得干净。"""

from __future__ import annotations

import pytest

from app.infra.oss import (
    AccessPolicy,
    StorageConfig,
    StorageFactory,
    close_storage_factory,
    get_storage_factory,
    set_storage_factory,
)


class FakeStorage:
    def __init__(self, config: StorageConfig) -> None:
        self.config = config
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


class RecordingConnector:
    def __init__(self) -> None:
        self.built: list[StorageConfig] = []
        self.storages: list[FakeStorage] = []

    async def __call__(self, config: StorageConfig) -> FakeStorage:
        self.built.append(config)
        storage = FakeStorage(config)
        self.storages.append(storage)
        return storage


def a_config(**overrides: object) -> StorageConfig:
    fields: dict[str, object] = {
        "config_key": "minio",
        "endpoint": "127.0.0.1:9000",
        "access_key": "skroc",
        "secret_key": "skroc123",
        "bucket_name": "skroc",
        "access_policy": AccessPolicy.PUBLIC,
    }
    fields.update(overrides)
    return StorageConfig(**fields)  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def _reset_singleton():
    """别让单例在用例之间串味。"""
    set_storage_factory(None)
    yield
    set_storage_factory(None)


async def test_the_same_config_reuses_one_client() -> None:
    connector = RecordingConnector()
    factory = StorageFactory(connector=connector)

    first = await factory.storage_for(a_config())
    second = await factory.storage_for(a_config())

    assert first is second
    assert len(connector.built) == 1


async def test_an_edited_config_gets_a_new_client() -> None:
    """改了桶或密钥还用旧客户端，文件会传进旧桶。"""
    connector = RecordingConnector()
    factory = StorageFactory(connector=connector)

    await factory.storage_for(a_config())
    await factory.storage_for(a_config(bucket_name="renamed"))

    assert len(connector.built) == 2


async def test_two_tenants_with_different_buckets_do_not_share_a_client() -> None:
    connector = RecordingConnector()
    factory = StorageFactory(connector=connector)

    await factory.storage_for(a_config(bucket_name="tenant-a"))
    await factory.storage_for(a_config(bucket_name="tenant-b"))

    assert len(connector.built) == 2


async def test_the_oldest_client_is_closed_when_the_cache_overflows() -> None:
    """改配置会留下用不到的旧客户端，不收的话进程活得越久闲置连接池越多。"""
    connector = RecordingConnector()
    factory = StorageFactory(connector=connector, max_clients=2)

    for index in range(3):
        await factory.storage_for(a_config(bucket_name=f"bucket-{index}"))

    assert [storage.closed for storage in connector.storages] == [True, False, False]


async def test_closing_the_factory_closes_every_client() -> None:
    connector = RecordingConnector()
    factory = StorageFactory(connector=connector)
    await factory.storage_for(a_config())
    await factory.storage_for(a_config(bucket_name="other"))

    await factory.aclose()

    assert all(storage.closed for storage in connector.storages)


def test_the_singleton_is_reused() -> None:
    assert get_storage_factory() is get_storage_factory()


async def test_closing_the_singleton_drops_it() -> None:
    """lifespan 退出之后再拿到的必须是新的，不能是一个已经关掉的。"""
    first = get_storage_factory()

    await close_storage_factory()

    assert get_storage_factory() is not first
