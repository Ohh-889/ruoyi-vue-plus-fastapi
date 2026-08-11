"""对象存储设施：一个 S3 客户端，加上按配置复用它的工厂。

    config.py      一份连接配置，以及外链、寻址方式怎么从它推出来
    client.py      S3 客户端本体和 ObjectStorage 协议
    factory.py     客户端缓存 + 全局单例
    exceptions.py  三类异常和它们对外的 HTTP 表现

**只有 S3 一种实现**：阿里云 OSS、腾讯云 COS、七牛、华为 OBS、MinIO 都兼容 S3 协议，换
服务商是换一行配置。

配置从哪来不归这里管 —— `app/modules/oss/` 从 `sys_oss_config` 表读出来传进来。这个方向
不能反：设施不认识数据库，也不认识租户。

用法：

    from app.infra.oss import get_storage_factory

    storage = await get_storage_factory().storage_for(config)
    await storage.upload(upload_file, key="2026/08/10/abc.png", content_type="image/png")

已知缺口：不支持分片上传的断点续传（单次 POST 上限 5GB，再大要自己接 multipart），
不做桶的创建和权限设置（按 RuoYi 的口径，桶由运维预先建好）。
"""

from app.infra.oss.client import (
    ObjectStat,
    ObjectStorage,
    ObjectStream,
    PresignedPost,
    Readable,
    S3ObjectStorage,
)
from app.infra.oss.config import AccessPolicy, StorageConfig
from app.infra.oss.exceptions import (
    OSS_ERROR_MAPPINGS,
    OssConfigError,
    OssError,
    OssObjectNotFound,
    OssTransferError,
)
from app.infra.oss.factory import (
    StorageFactory,
    close_storage_factory,
    get_storage_factory,
    set_storage_factory,
)

__all__ = [
    "OSS_ERROR_MAPPINGS",
    "AccessPolicy",
    "ObjectStat",
    "ObjectStorage",
    "ObjectStream",
    "OssConfigError",
    "OssError",
    "OssObjectNotFound",
    "OssTransferError",
    "PresignedPost",
    "Readable",
    "S3ObjectStorage",
    "StorageConfig",
    "StorageFactory",
    "close_storage_factory",
    "get_storage_factory",
    "set_storage_factory",
]
