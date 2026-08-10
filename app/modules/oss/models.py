"""OSS 的两张表：文件记录和存储配置。

`Oss` 只保存对象的元数据，文件内容在对象存储那边；`file_name` 存的是对象 key，删除和下载
都靠它。ext1 保留 RuoYi 的 JSON 字符串存储方式，结构由写它的用例负责，见 `service.py` 的
`OssExt`。

`OssConfig` 是"连哪个桶"这份配置本身，对应 RuoYi 的 `sys_oss_config`。**放在数据库里而不是
环境变量里**，是为了让存储配置能在后台页面上改、能按租户各配各的。secret_key 因此是明文存
在库里的（和 RuoYi 一致），这张表的读写权限要卡住。

两张表都带租户列：文件按租户隔离，配置也按租户隔离。
"""

from __future__ import annotations

from sqlalchemy import BigInteger, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.infra.db import TenantBase
from app.infra.oss import AccessPolicy
from app.modules.oss.constants import ConfigStatus, HttpsFlag

_EMPTY = text("''")


class Oss(TenantBase):
    __tablename__ = "sys_oss"
    __table_args__ = (
        Index("ix_sys_oss_tenant_id_oss_id", "tenant_id", "oss_id"),
        {"comment": "OSS对象存储表"},
    )

    id: Mapped[int] = mapped_column(
        "oss_id",
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="对象存储主键",
    )
    file_name: Mapped[str] = mapped_column(
        String(255), default="", server_default=_EMPTY, comment="文件名"
    )
    original_name: Mapped[str] = mapped_column(
        String(255), default="", server_default=_EMPTY, comment="原名"
    )
    file_suffix: Mapped[str] = mapped_column(
        String(10), default="", server_default=_EMPTY, comment="文件后缀名"
    )
    url: Mapped[str] = mapped_column(String(500), comment="URL地址")
    ext1: Mapped[str | None] = mapped_column(Text, comment="扩展字段")
    service: Mapped[str] = mapped_column(
        String(20), default="minio", server_default="minio", comment="服务商"
    )


class OssConfig(TenantBase):
    """一套对象存储配置。同一个租户下 `config_key` 唯一，`status='0'` 的那条是默认配置。"""

    __tablename__ = "sys_oss_config"
    __table_args__ = (
        # 同一个租户内配置名不能重复。RuoYi 那张表上没有这条约束，只在 service 里查重，
        # 并发的两个新增都能通过，之后"按名字取配置"就成了两行里挑一行。
        UniqueConstraint("tenant_id", "config_key", name="uq_sys_oss_config_tenant_id_config_key"),
        {"comment": "对象存储配置表"},
    )

    id: Mapped[int] = mapped_column(
        "oss_config_id",
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="主键",
    )
    config_key: Mapped[str] = mapped_column(
        String(20), default="", server_default=_EMPTY, comment="配置key"
    )
    access_key: Mapped[str] = mapped_column(
        String(255), default="", server_default=_EMPTY, comment="accessKey"
    )
    secret_key: Mapped[str] = mapped_column(
        String(255), default="", server_default=_EMPTY, comment="秘钥"
    )
    bucket_name: Mapped[str] = mapped_column(
        String(255), default="", server_default=_EMPTY, comment="桶名称"
    )
    prefix: Mapped[str] = mapped_column(
        String(255), default="", server_default=_EMPTY, comment="前缀"
    )
    endpoint: Mapped[str] = mapped_column(
        String(255), default="", server_default=_EMPTY, comment="访问站点"
    )
    domain: Mapped[str] = mapped_column(
        String(255), default="", server_default=_EMPTY, comment="自定义域名"
    )
    is_https: Mapped[str] = mapped_column(
        String(1),
        default=HttpsFlag.NO,
        server_default=HttpsFlag.NO.value,
        comment="是否https（Y=是,N=否）",
    )
    region: Mapped[str] = mapped_column(
        String(255), default="", server_default=_EMPTY, comment="域"
    )
    access_policy: Mapped[str] = mapped_column(
        String(1),
        default=AccessPolicy.PUBLIC,
        server_default=AccessPolicy.PUBLIC.value,
        comment="桶权限类型(0private 1public 2custom)",
    )
    status: Mapped[str] = mapped_column(
        String(1),
        default=ConfigStatus.SPARE,
        server_default=ConfigStatus.SPARE.value,
        comment="是否默认（0=是,1=否）",
    )
    ext1: Mapped[str | None] = mapped_column(String(255), comment="扩展字段")
    remark: Mapped[str | None] = mapped_column(String(500), comment="备注")
