"""系统授权客户端表。

"这个端能不能用这种方式登录"是长在这张表上的规则，写在 `ensure_grant_allowed` 里。
client_secret 如何校验、client_id 如何生成，仍然属于后续的客户端管理。
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import BigInteger, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.infra.db import AuditedBase
from app.infra.db.mixins import SoftDeleteMixin
from app.modules.client.constants import (
    DEFAULT_ACTIVE_TIMEOUT_SECONDS,
    DEFAULT_TOKEN_TIMEOUT_SECONDS,
    GRANT_TYPE_SEPARATOR,
)
from app.modules.client.exceptions import ClientDisabled, GrantTypeNotAllowed
from app.shared.enums import Status


class Client(SoftDeleteMixin, AuditedBase):
    __tablename__ = "sys_client"
    __table_args__ = ({"comment": "系统授权表"},)

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="id",
    )
    client_id: Mapped[str | None] = mapped_column(String(64), comment="客户端id")
    client_key: Mapped[str | None] = mapped_column(String(32), comment="客户端key")
    client_secret: Mapped[str | None] = mapped_column(String(255), comment="客户端秘钥")
    grant_type: Mapped[str | None] = mapped_column(String(255), comment="授权类型")
    device_type: Mapped[str | None] = mapped_column(String(32), comment="设备类型")
    active_timeout: Mapped[int] = mapped_column(
        Integer,
        default=DEFAULT_ACTIVE_TIMEOUT_SECONDS,
        server_default=str(DEFAULT_ACTIVE_TIMEOUT_SECONDS),
        comment="token活跃超时时间",
    )
    timeout: Mapped[int] = mapped_column(
        Integer,
        default=DEFAULT_TOKEN_TIMEOUT_SECONDS,
        server_default=str(DEFAULT_TOKEN_TIMEOUT_SECONDS),
        comment="token固定超时时间",
    )
    status: Mapped[str] = mapped_column(
        String(1),
        default=Status.NORMAL,
        server_default=Status.NORMAL.value,
        comment="状态（0正常 1停用）",
    )

    @property
    def access_ttl(self) -> timedelta | None:
        """这个端的**短令牌**（访问令牌）多久过期。`None` 表示不设期限。

        建表时的默认值 1800 秒，和全局的 `AUTH_ACCESS_TOKEN_EXPIRE_MINUTES`（30 分钟）
        正好是同一个数——这两列配的就是那两个全局时长按端拆开的版本。

        `-1` 是这一列约定的"永不过期"（`MIN_TIMEOUT_SECONDS`）。`0` 一起归到这里：照字面
        算成"签发即过期"的话，这个端登进来的人第一个请求就是 401，那不会是任何人配 0 的本意。

        列名来自 sa-token 的 `activeTimeout`，那边是单令牌模型下的"闲置超时"。这里是
        access + refresh 双令牌，没有精确对应物；短令牌到期要靠续签换新，"多久得回来续一次"
        正是这一列在这套模型下的意思。真正的闲置超时是另一件事，仍然全局配
        （`AUTH_IDLE_TIMEOUT_MINUTES`），见 auth 模块 README。
        """
        return timedelta(seconds=self.active_timeout) if self.active_timeout > 0 else None

    @property
    def session_ttl(self) -> timedelta | None:
        """这个端的**长令牌**（刷新令牌）多久过期，也就是整条会话的寿命。`None` 表示不限。

        对应 sa-token 的 `timeout`，默认值 7 天和全局的 `AUTH_REFRESH_TOKEN_EXPIRE_DAYS`
        一致。短令牌到期能续签，长令牌续不动了才要重新登录。

        `-1` / `0` 的解读同 `access_ttl`。**不设期限的代价是那几个 key 不再自己回收**，
        只能靠登出和踢人清，见 `TokenRepository._issue`。
        """
        return timedelta(seconds=self.timeout) if self.timeout > 0 else None

    @property
    def grant_types(self) -> list[str]:
        """这个端开通了哪些登录方式。列为空表示一种都没开通。"""
        if not self.grant_type:
            return []
        parts = (part.strip() for part in self.grant_type.split(GRANT_TYPE_SEPARATOR))
        return [part for part in parts if part]

    def ensure_grant_allowed(self, grant_type: str) -> None:
        """这个端能不能用这种方式登录。登录接口每次都要过这一道。

        切开逐个比对，不用子串匹配：`sms` 会命中 `sms_code`，空串则命中一切，等于谁都能
        绕过这道检查。

        没开通比停用先判，和 RuoYi 的顺序一致：停用是运维改的状态，没开通是调用方传错了，
        后者更常见也更该先说。
        """
        if grant_type not in self.grant_types:
            raise GrantTypeNotAllowed(self.client_id, grant_type)
        if self.status != Status.NORMAL:
            raise ClientDisabled(self.client_id)
