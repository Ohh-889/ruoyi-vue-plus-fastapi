"""外部渠道投递：渲染 → 交给适配器 → 记回执 / 退避重试。

# 重试分两层，判据只有一个

    这次重试要不要跨越进程重启？
      不要 → taskiq 的 SimpleRetryMiddleware（内存、秒级、便宜）
      要   → 这里的 attempts + next_retry_at（落库、可观测、能退避到小时级）

只用 taskiq 重试的后果：供应商宕机 10 分钟，期间发版一次，那批在途重试全没了 ——
而且没有任何痕迹。只用表的后果：一次 MySQL 死锁要等 1 秒才重试，而它立刻重试就成功了。

# 退避必须加抖动

不加的话，供应商恢复的瞬间上万条积压任务会退避到同一秒，把刚恢复的服务再打挂一次。
"""

from __future__ import annotations

import random
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import tenant_scope
from app.infra.db.mixins import DelFlag
from app.modules.notification.channels.base import (
    ChannelAdapter,
    ChannelDisabled,
    ChannelPermanent,
    ChannelRetryable,
    DeliveryTarget,
)
from app.modules.notification.constants import Channel, DeliveryState, TaskKind
from app.modules.notification.models import NotifyDelivery, NotifyMsg, NotifyTask
from app.modules.notification.repository import DeliveryRepository, MsgRepository
from app.modules.notification.snowflake import next_id
from app.modules.notification.templates import (
    TemplateNotFound,
    TemplateRegistry,
    TemplateVariableMissing,
)
from app.modules.user.models import User
from app.shared.enums import Status

logger = structlog.get_logger(__name__)

# 退避上限 1 小时：再长的话供应商恢复之后积压会拖很久才发完，而通知过了一小时基本失去价值。
_MAX_BACKOFF_SECONDS = 3600
# 抖动比例。0.3 意味着 8 分钟的退避会散布在 8~10.4 分钟之间。
_JITTER_RATIO = 0.3


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def next_retry_at(attempts: int) -> datetime:
    """指数退避 + 抖动。attempts 是已经试过的次数。"""
    backoff = min(2**attempts, _MAX_BACKOFF_SECONDS)
    jitter = random.uniform(0, backoff * _JITTER_RATIO)
    return _now() + timedelta(seconds=backoff + jitter)


async def queue_due_deliveries(session: AsyncSession, *, limit: int) -> None:
    """把到期的首次投递和重试交给 relay，由它统一提交、派发和回收。"""
    rows = await DeliveryRepository(session).claim_pending(limit=limit)
    if not rows:
        return

    # 每次重试有独立的任务。上次发送结束后的迟到回执只能确认上次的任务。
    now = _now()
    session.add_all(
        NotifyTask(
            id=next_id(),
            kind=TaskKind.DELIVER.value,
            payload={"delivery_id": row.id, "attempt": row.attempts},
            dedupe_key=f"{TaskKind.DELIVER.value}:{row.msg_id}:{row.id}:{row.attempts}",
            fire_at=now,
            created_at=now,
        )
        for row in rows
    )
    await session.flush()


class DeliveryService:
    """一条投递的执行。自己管事务 —— 它跑在后台任务里，不在请求的事务边界内。"""

    def __init__(
        self,
        session: AsyncSession,
        *,
        adapters: Mapping[Channel, ChannelAdapter],
        templates: TemplateRegistry,
    ) -> None:
        self._session = session
        self._adapters = adapters
        self._templates = templates
        self._deliveries = DeliveryRepository(session)
        self._msgs = MsgRepository(session)

    async def deliver(self, delivery_id: int, *, attempt: int) -> bool:
        """发一条。返回是否成功。

        所有失败路径都落库（state + last_error + next_retry_at），所以"为什么这个人没收到
        邮件"永远有据可查 —— 这是投递记录存在的唯一理由。
        """
        delivery = await self._deliveries.lock_for_send(delivery_id, attempt)
        if delivery is None:
            logger.info("投递已失效，跳过", delivery_id=delivery_id, attempt=attempt)
            return False

        msg = await self._msgs.find_for_worker(delivery.msg_id)
        if msg is None:
            await self._fail(delivery, "关联消息已不存在", permanent=True)
            return False

        # 撤回的消息不发。撤回时已经取消了 pending 的投递，这里是第二道闸 ——
        # 撤回和投递之间有个窗口，没有这道闸的话窗口里领到的那批还是会发出去。
        if msg.revoke_time is not None:
            await self._cancel(delivery, "消息已撤回")
            return False

        adapter = self._adapters.get(Channel(delivery.channel))
        if adapter is None:
            # P0 只注册了邮件。规则里出现 sms 时走这里：标 cancelled 而不是反复重试，
            # 这样 P1 打开短信只是注册一个适配器，历史数据也不会突然被补发。
            await self._cancel(delivery, f"渠道 {delivery.channel} 未启用")
            return False

        with tenant_scope(msg.tenant_id):
            target = await self._target_of(delivery.user_id)
        if target is None:
            await self._fail(delivery, "收件人不存在或已停用", permanent=True)
            return False

        try:
            payload = self._templates.render(
                "notification.generic",
                Channel(delivery.channel),
                {"title": msg.title, "summary": msg.summary, "body": msg.body or ""},
                locale=target.locale,
            )
        except (TemplateNotFound, TemplateVariableMissing) as exc:
            # 渲染失败是装配问题，重试不会好。宁可让它进死信并告警，
            # 也不发一封带着 ${title} 的邮件出去 —— 后者会被用户截图。
            await self._fail(delivery, f"渲染失败：{exc}", permanent=True)
            logger.error("模板渲染失败", delivery_id=delivery_id, exc_info=True)
            return False

        try:
            provider_id = await adapter.send(target, payload)
        except ChannelDisabled as exc:
            await self._cancel(delivery, str(exc))
            return False
        except ChannelPermanent as exc:
            await self._fail(delivery, str(exc), permanent=True)
            return False
        except ChannelRetryable as exc:
            await self._fail(delivery, str(exc), permanent=False)
            return False
        except Exception as exc:  # noqa: BLE001
            # 适配器抛了没分类的异常。当可重试处理 —— 把未知错误当永久失败会静默丢消息，
            # 而多试几次的代价只是几条日志。
            await self._fail(delivery, f"未分类错误：{exc}", permanent=False)
            logger.exception("投递抛出未分类异常", delivery_id=delivery_id)
            return False

        await self._deliveries.mark_sent(delivery.id, provider_id)
        await self._session.commit()
        return True

    async def _target_of(self, user_id: int) -> DeliveryTarget | None:
        """查收件人的地址。适配器不查库，地址由这里准备好传进去。"""
        # 退避期间账号可能已被停用或删除，发信前重新检查在册状态。
        user = await self._session.scalar(
            select(User).where(
                User.id == user_id, User.del_flag == DelFlag.EXISTS, User.status == Status.NORMAL
            )
        )
        if user is None:
            return None
        return DeliveryTarget(user_id=user_id, email=user.email, phone=user.phonenumber)

    async def _fail(self, delivery: NotifyDelivery, error: str, *, permanent: bool) -> None:
        exhausted = permanent or delivery.attempts >= delivery.max_attempts
        await self._deliveries.mark_failed(
            delivery.id,
            error,
            retry_at=None if exhausted else next_retry_at(delivery.attempts),
        )
        await self._session.commit()
        if exhausted:
            # 进死信要能被监控发现：这是"某个用户永远收不到邮件"的唯一线索
            logger.error(
                "投递终止",
                delivery_id=delivery.id,
                channel=delivery.channel,
                attempts=delivery.attempts,
                reason=error,
            )

    async def _cancel(self, delivery: NotifyDelivery, reason: str) -> None:
        await self._session.execute(
            update(NotifyDelivery)
            .where(NotifyDelivery.id == delivery.id)
            .values(state=DeliveryState.CANCELLED.value, last_error=reason, finish_time=_now())
        )
        await self._session.commit()


async def channel_stats_of(session: AsyncSession, msg_id: int) -> dict[str, int]:
    """按 渠道.状态 统计投递。管理端的"这条公告发出去多少"要它。

    做成模块级函数而不是 DeliveryService 的方法：查统计不需要适配器和模板注册表，
    为了看一眼数字去装一整套投递依赖不划算。
    """
    from sqlalchemy import func

    rows = (
        await session.execute(
            select(NotifyDelivery.channel, NotifyDelivery.state, func.count())
            .where(NotifyDelivery.msg_id == msg_id)
            .group_by(NotifyDelivery.channel, NotifyDelivery.state)
        )
    ).all()
    return {f"{channel}.{state}": int(count) for channel, state, count in rows}


async def unsent_channels_of(session: AsyncSession, msg: NotifyMsg) -> dict[str, int]:
    """这条消息还有多少投递没发出去。撤回确认弹窗要用它算"已发送的邮件无法撤回"。"""
    from sqlalchemy import func

    rows = (
        await session.execute(
            select(NotifyDelivery.channel, func.count())
            .where(
                NotifyDelivery.msg_id == msg.id,
                NotifyDelivery.state == DeliveryState.SENT.value,
            )
            .group_by(NotifyDelivery.channel)
        )
    ).all()
    return {channel: int(count) for channel, count in rows}
