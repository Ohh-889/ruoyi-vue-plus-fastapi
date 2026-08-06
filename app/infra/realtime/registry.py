"""当前进程内的实时连接注册表。"""

from __future__ import annotations

import asyncio
import logging

from app.infra.realtime.connection import (
    ConnectionSink,
    ManagedConnection,
    OutboundBufferFull,
    OutboundMessageTooLarge,
)
from app.infra.realtime.constants import (
    INTERNAL_ERROR,
    POLICY_VIOLATION,
    SERVICE_RESTART,
    TRY_AGAIN_LATER,
)

logger = logging.getLogger(__name__)


class ConnectionRegistry:
    """保存本进程连接，并提供定向发送和群发。

    一个用户对应多个连接，允许多个浏览器、设备和标签页同时在线。断开时按 connection_id
    精确删除，旧连接的清理回调不会误删刚建立的新连接。

    WebSocket 和 SSE 共用同一张表：业务代码只说"发给用户 7"，不该关心那个人用的是哪种
    传输，也不该在换传输时改一行业务代码。
    """

    def __init__(self) -> None:
        self._connections: dict[int, dict[str, ManagedConnection]] = {}
        self._lock = asyncio.Lock()

    async def connect(
        self,
        sink: ConnectionSink,
        user_id: int,
        *,
        tenant_id: str,
        transport: str,
        send_timeout: float = 10.0,
        buffer_size_limit: int = 64_000,
        queue_size_limit: int = 100,
    ) -> ManagedConnection:
        """登记一条连接。

        `tenant_id` 没有默认值：漏传的连接收不到本租户的群发，而那种漏投不会报错，只会变成
        "有的人收得到有的人收不到"，从日志里看不出来。
        """
        await sink.open()
        connection = ManagedConnection(
            user_id=user_id,
            tenant_id=tenant_id,
            sink=sink,
            transport=transport,
            send_timeout=send_timeout,
            buffer_size_limit=buffer_size_limit,
            queue_size_limit=queue_size_limit,
        )
        connection.start()
        async with self._lock:
            self._connections.setdefault(user_id, {})[connection.id] = connection
        return connection

    async def disconnect(
        self,
        connection: ManagedConnection,
        *,
        code: int | None = None,
        reason: str = "",
    ) -> None:
        """摘除连接并停止它的写协程，给了 code 就顺带关闭传输端。

        主动踢连接时必须走 code 这条路，先摘再关：反过来先关后摘的话，两步之间连接
        已经关了却还留在注册表里，并发的群发会选中它、发失败、再走一遍清理。
        """
        async with self._lock:
            user_connections = self._connections.get(connection.user_id)
            if user_connections is not None:
                user_connections.pop(connection.id, None)
                if not user_connections:
                    self._connections.pop(connection.user_id, None)
        if code is None:
            await connection.stop()
        else:
            await connection.close(code=code, reason=reason)

    async def disconnect_user(
        self,
        user_id: int,
        *,
        code: int = POLICY_VIOLATION,
        reason: str = "",
    ) -> int:
        """踢掉该用户在本进程的全部连接，返回踢掉的条数。

        默认用 1008 而不是 1007：前端拿到 1008 会停止重连，用于登出、封禁、会话失效这类
        "这次登录已经结束"的场景。只作用于本进程，多实例下要广播一条踢人指令。
        """
        async with self._lock:
            connections = list(self._connections.pop(user_id, {}).values())
        await asyncio.gather(
            *(connection.close(code=code, reason=reason) for connection in connections),
            return_exceptions=True,
        )
        return len(connections)

    async def online_user_ids(self) -> set[int]:
        """本进程当前有连接的用户 id。

        返回的是拷贝，调用方遍历期间连接增减都不受影响；这也意味着它只是一张瞬时快照。
        多实例部署时它不等于全站在线用户，那份数据要各实例上报到 redis 再汇总。
        """
        async with self._lock:
            return set(self._connections)

    async def has_user(self, user_id: int) -> bool:
        async with self._lock:
            return bool(self._connections.get(user_id))

    async def connection_count(self, user_id: int | None = None) -> int:
        async with self._lock:
            if user_id is not None:
                return len(self._connections.get(user_id, {}))
            return sum(len(connections) for connections in self._connections.values())

    async def send_to_user(self, user_id: int, message: str) -> int:
        """发给该用户在本进程的全部连接，返回发送成功的连接数。

        只覆盖本进程。多实例部署要让其他机器上的连接也收到，走 runtime 的 send_to_users。
        """
        connections = await self._snapshot(user_id)
        return await self._send(connections, message)

    async def broadcast(self, message: str, *, tenant_id: str | None = None) -> int:
        """发给本进程的在线连接，返回发送成功的连接数。

        给了 `tenant_id` 就只发给这个租户的连接，别的租户的人收不到。不给是真·全员，只有
        运维公告这类跨租户的内容才该这么发。

        同样只覆盖本进程，跨实例走 runtime 的 send_to_all。
        """
        connections = await self._snapshot(tenant_id=tenant_id)
        return await self._send(connections, message)

    async def close_all(self) -> None:
        async with self._lock:
            connections = [
                connection
                for user_connections in self._connections.values()
                for connection in user_connections.values()
            ]
            self._connections.clear()
        await asyncio.gather(
            *(
                connection.close(code=SERVICE_RESTART, reason="实时推送服务正在关闭")
                for connection in connections
            ),
            return_exceptions=True,
        )

    async def _snapshot(
        self, user_id: int | None = None, *, tenant_id: str | None = None
    ) -> list[ManagedConnection]:
        """把目标连接拷成列表，让后续的发送可以在锁外进行。

        发送要 await，而 connect / disconnect 随时会改这两层字典。持锁发送会让一个慢客户端
        堵住进程里所有的连接操作；直接遍历原字典发送，则会在中途撞上 dictionary changed
        size during iteration。拷贝的代价是可能发给一条刚断开的连接，那条会以
        ConnectionSendError 结束，由 _send 顺手清理掉。
        """
        async with self._lock:
            if user_id is not None:
                return list(self._connections.get(user_id, {}).values())
            return [
                connection
                for connections in self._connections.values()
                for connection in connections.values()
                if tenant_id is None or connection.tenant_id == tenant_id
            ]

    async def _send(self, connections: list[ManagedConnection], message: str) -> int:
        """并发发给这批连接，清掉发失败的，返回成功交给传输端的连接数。

        计数只说明消息已经写出去了。这两种传输都没有应用层回执，客户端有没有真的处理，
        这里不知道也不保证。

        gather 必须带 return_exceptions=True：否则第一个异常会立刻上抛，剩下的连接虽然还在
        发，结果却没人收，成功数和清理都会漏。
        """
        if not connections:
            return 0
        size = len(message.encode())
        results = await asyncio.gather(
            *(connection.send_text(message, size=size) for connection in connections),
            return_exceptions=True,
        )
        failed = [
            (connection, result)
            for connection, result in zip(connections, results, strict=True)
            if isinstance(result, BaseException)
        ]
        # 失败的多半是慢客户端，它们的 close 同样可能卡住，串行清理会让第一个拖住其余的
        await asyncio.gather(
            *(self._handle_failure(connection, error) for connection, error in failed),
            return_exceptions=True,
        )
        return len(connections) - len(failed)

    async def _handle_failure(self, connection: ManagedConnection, error: BaseException) -> None:
        if isinstance(error, OutboundMessageTooLarge):
            # 服务端推了超预算的消息，连接本身是好的。踢掉它等于把服务端的 bug 转嫁成
            # 一次全员掉线，而重连之后同样发不出去。
            logger.error(
                "消息超过出站缓冲上限 transport=%s connection_id=%s user_id=%s: %s",
                connection.transport,
                connection.id,
                connection.user_id,
                error,
            )
            return
        if isinstance(error, OutboundBufferFull | TimeoutError):
            code, reason = TRY_AGAIN_LATER, "客户端接收速度过慢"
        else:
            code, reason = INTERNAL_ERROR, "消息发送失败"
        await self.disconnect(connection, code=code, reason=reason)
