"""外链和寻址方式怎么从一份配置推出来。

这几条是最容易出错也最难在集成环境里发现的部分：寻址方式选错的表现是"上传成功但链接 404"。
"""

from __future__ import annotations

from app.infra.oss import AccessPolicy, StorageConfig


def a_config(**overrides: object) -> StorageConfig:
    fields: dict[str, object] = {
        "config_key": "minio",
        "endpoint": "127.0.0.1:9000",
        "access_key": "skroc",
        "secret_key": "skroc123",
        "bucket_name": "skroc",
        "prefix": "",
        "domain": "",
        "region": "",
        "is_https": False,
        "access_policy": AccessPolicy.PUBLIC,
    }
    fields.update(overrides)
    return StorageConfig(**fields)  # type: ignore[arg-type]


def test_a_self_hosted_endpoint_uses_path_style() -> None:
    """MinIO 只支持路径式，用虚拟主机式会解析成一个不存在的域名。"""
    assert a_config().path_style is True


def test_a_cloud_endpoint_uses_virtual_host_style() -> None:
    assert a_config(endpoint="oss-cn-beijing.aliyuncs.com").path_style is False


def test_a_self_hosted_url_puts_the_bucket_in_the_path() -> None:
    config = a_config()

    assert config.public_url("a/b.png") == "http://127.0.0.1:9000/skroc/a/b.png"


def test_a_cloud_url_puts_the_bucket_in_the_host() -> None:
    config = a_config(endpoint="oss-cn-beijing.aliyuncs.com", is_https=True)

    assert config.public_url("a/b.png") == "https://skroc.oss-cn-beijing.aliyuncs.com/a/b.png"


def test_a_custom_domain_replaces_the_endpoint() -> None:
    config = a_config(domain="cdn.example.com")

    assert config.public_url("a/b.png") == "http://cdn.example.com/skroc/a/b.png"


def test_a_custom_domain_may_carry_its_own_scheme() -> None:
    """接管一个已经存了 https://… 的库时，那些配置照样要能用。"""
    config = a_config(domain="https://cdn.example.com")

    assert config.public_url("a/b.png") == "https://cdn.example.com/skroc/a/b.png"


def test_presigning_signs_on_the_custom_domain() -> None:
    """签名必须签在客户端最终访问的那个域名上，否则一用就是 SignatureDoesNotMatch。"""
    config = a_config(domain="cdn.example.com")

    assert config.presign_endpoint_url == "http://cdn.example.com"
    assert config.endpoint_url == "http://127.0.0.1:9000"


def test_an_empty_region_falls_back_to_a_widely_supported_one() -> None:
    """S3 签名里必须有 region，自建的不校验它。"""
    assert a_config().signing_region == "us-east-1"


def test_configs_with_the_same_fields_are_the_same_cache_key() -> None:
    """客户端缓存拿它当 key，值相等就该复用同一个客户端。"""
    assert a_config() == a_config()
    assert hash(a_config()) == hash(a_config())
