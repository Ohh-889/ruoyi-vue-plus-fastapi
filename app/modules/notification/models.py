"""通知模块的表。

三个模型分离对应三个不同的基数，这是整个模块的地基：

    NotifyEvent   业务事实      一条事件一行，幂等键唯一
    NotifyMsg     给人看的内容   一条事件可能生成多条消息（不同受众/不同文案）
    NotifyInbox   用户与消息的关系   唯一带 user_id 的表，只存状态

压成一张表（user_id + title + content + is_read 同行）的后果：给 1 万人发一条公告就是
1 万行相同文案，撤回要 UPDATE 1 万行，改文案不可能，"这条公告已读多少"要全表扫。

**只有 NotifyEvent 和 NotifyMsg 带 tenant_id。** 其余表要么按 user_id 访问（user_id
全局唯一，租户过滤给不出额外保护），要么租户是它指向的实体的属性（task 指向 msg）。
这不只是省一列 —— `tests/infra/db/test_tenant.py` 要求带 tenant_id 的表必须有一个以它
打头的索引，而这些表没有任何查询会以 tenant_id 打头，加了纯浪费。

不带 tenant_id 的代价是失去自动租户过滤这道保险，换成一条纪律：**inbox / cursor /
bcast_state / preference 相关接口的 user_id 永远取自 CurrentUserDep，接口签名里不许
出现 user_id 参数。**
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.infra.db import AuditedBase, Base, TenantBase
from app.modules.notification.constants import (
    ActionState,
    DeliveryState,
    FanoutState,
    MsgStatus,
    TaskState,
)

# 毫秒精度的时间列。
#
# **必须显式给 MySQL 加 fsp=3。** 光写 DateTime() 在 MySQL 上是 DATETIME（秒精度），
# 而 server_default 是 CURRENT_TIMESTAMP(3) —— 毫秒会被静默截掉，同一秒内的多个退避任务
# 排序变成不确定的，滑动窗口的 LEAST(now+window, open_time+max) 也算不准。
# sqlite 没有 fsp 概念，它按 ISO 字符串存，精度天然够。
#
# 统一存 UTC。项目要求部署时把 MySQL 的 time_zone 设成 '+00:00'（见 infra/db/mixins.py），
# 否则 now(3) 算出来的是服务端本地时间，换个时区的从库上读出来差几个小时且不报错。
_MS = DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql")

# 带**服务端默认值**的时间列。故意是秒精度（不带 fsp），因为两边的方言互相矛盾：
#
#   MySQL   DATETIME(3) 的 DEFAULT 必须写成 CURRENT_TIMESTAMP(3)，精度不匹配直接建表失败
#   sqlite  不认 CURRENT_TIMESTAMP(3) 这种带参数的形式
#
# 而 server_default 不支持 with_variant，没法一列两写。所以带默认值的列统一降到秒精度，
# 用裸 CURRENT_TIMESTAMP —— 两边都认。
#
# 代价可以接受：带默认值的只有 created_at / updated_at / next_retry_at 这类"记一下什么
# 时候的事"，它们不参与需要毫秒区分的排序。真正要毫秒的是 fire_at，那个由应用算好再写，
# 走的是 _MS。
#
# 不用 func.now()，理由同 infra/db/mixins.py：它在 MySQL 上渲染成 now()，而 MySQL 把默认值
# 读回来报的是 CURRENT_TIMESTAMP，两边对不上，autogenerate 每次都多生成一条空迁移。
_SEC = DateTime()
_NOW = text("CURRENT_TIMESTAMP")

# 正文列。MySQL 用 LONGTEXT，sqlite（测试）用 TEXT。
_BODY = Text().with_variant(LONGTEXT, "mysql")

# 雪花主键。sqlite 上 BigInteger 也够（63 位），加 variant 只为和项目其余表一致。
_ID = BigInteger().with_variant(Integer, "sqlite")


class NotifyEvent(TenantBase):
    """业务事件。幂等边界就在这张表的唯一键上。

    载荷只放引用和摘要，不放 PII 全文：这张表是永久保留的审计源，把身份证号写进去意味着
    GDPR 删除请求要去改历史事件。要完整内容就在渲染时回查业务库，渲染结果落在 NotifyMsg
    上（那张表按留存策略清理）。
    """

    __tablename__ = "sys_notify_event"
    __table_args__ = (
        # ★ 全系统唯一的幂等保证。摄入只做 INSERT ... ON DUPLICATE KEY，
        # 应用层不许再写"先查有没有"——那是 check-then-act，两个 worker 同时消费就重。
        UniqueConstraint("tenant_id", "dedupe_key", name="uq_sys_notify_event_dedupe"),
        Index("ix_sys_notify_event_tenant_type", "tenant_id", "event_type", "event_id"),
        {"comment": "通知事件"},
    )

    id: Mapped[int] = mapped_column(
        "event_id", _ID, primary_key=True, autoincrement=False, comment="事件ID（雪花）"
    )
    dedupe_key: Mapped[str] = mapped_column(
        String(200), comment="幂等键，业务方构造，如 flow.approved:1938"
    )
    event_type: Mapped[str] = mapped_column(String(100), comment="事件类型，对应 rules.py 的规则键")
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, comment="事件载荷，只放引用和摘要")
    occurred_at: Mapped[datetime] = mapped_column(_MS, comment="业务事实发生时间（UTC）")
    produced_by: Mapped[str] = mapped_column(String(100), comment="来源模块，排查用")


class NotifyMsg(TenantBase):
    """一条给人看的消息。内容只存在这一行里 —— 所以改一条发给 5000 人的公告是一条 UPDATE。"""

    __tablename__ = "sys_notify_msg"
    __table_args__ = (
        UniqueConstraint("tenant_id", "bcast_seq", name="uq_sys_notify_msg_bcast"),
        # 全员公告 feed（读扩散）
        Index("ix_sys_notify_msg_bcast_feed", "tenant_id", "status", "bcast_seq"),
        # 管理端列表。同时满足"tenant_id 必须是某索引最左列"那条守门测试
        Index("ix_sys_notify_msg_admin", "tenant_id", "status", "msg_id"),
        Index("ix_sys_notify_msg_fanout", "fanout_state", "msg_id"),
        Index("ix_sys_notify_msg_event", "event_id"),
        {"comment": "通知消息"},
    )

    id: Mapped[int] = mapped_column(
        "msg_id", _ID, primary_key=True, autoincrement=False, comment="消息ID（雪花）"
    )
    event_id: Mapped[int | None] = mapped_column(
        _ID, nullable=True, comment="NULL 表示人工发布的公告"
    )

    # 三条正交轴。category 只管展示分组，不参与投递决策
    category: Mapped[str] = mapped_column(String(20), comment="展示分组")
    intent: Mapped[str] = mapped_column(String(20), comment="时间自由度：能否延迟/合并/静音")
    priority: Mapped[str] = mapped_column(String(20), server_default="normal", comment="优先级")

    title: Mapped[str] = mapped_column(String(255), comment="标题")
    summary: Mapped[str] = mapped_column(String(500), comment="摘要")
    body: Mapped[str | None] = mapped_column(
        _BODY, nullable=True, comment="详情。列表接口不查这列。写入时已净化"
    )
    ref_type: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="关联业务类型")
    ref_id: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="关联业务ID")
    action: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True, comment="{kind,label,target} 或 NULL"
    )
    collapse_key: Mapped[str | None] = mapped_column(
        String(200), nullable=True, comment="客户端分组键，冗余到 inbox 行"
    )

    # 受众定义原样保留：撤回和统计都要靠它
    audience: Mapped[dict[str, Any]] = mapped_column(JSON, comment="受众定义")
    audience_size: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="展开人数，发布前预览写入"
    )

    status: Mapped[str] = mapped_column(
        String(20), server_default=MsgStatus.DRAFT.value, comment="草稿/待发/已发/已撤回"
    )
    revision: Mapped[int] = mapped_column(
        Integer, server_default="1", comment="乐观锁 + 投递幂等键的一部分"
    )
    publish_time: Mapped[datetime | None] = mapped_column(_MS, nullable=True)
    expire_time: Mapped[datetime | None] = mapped_column(_MS, nullable=True)
    revoke_time: Mapped[datetime | None] = mapped_column(_MS, nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # 仅 audience.kind='all' 的读扩散消息有值。租户内单调
    bcast_seq: Mapped[int | None] = mapped_column(
        _ID, nullable=True, comment="全员公告序号，读扩散水位用"
    )

    fanout_state: Mapped[str] = mapped_column(
        String(20), server_default=FanoutState.PENDING.value, comment="扇出进度"
    )
    fanout_cursor: Mapped[int | None] = mapped_column(
        _ID, nullable=True, comment="扇出续跑游标，记到哪个 user_id"
    )


class NotifyMsgRevision(AuditedBase):
    """修订历史。存**前值**：当前值在 NotifyMsg 上，历史链只需要每次改之前是什么。

    公告是有法律效力的东西（HR 通知、制度变更、价格调整），"我当时收到的是哪个版本"会被
    追究。不带 tenant_id：访问路径必然是"先取 msg（已过租户过滤），再取它的修订"。
    """

    __tablename__ = "sys_notify_msg_revision"
    __table_args__ = (
        UniqueConstraint("msg_id", "revision", name="uq_sys_notify_msg_revision_msg"),
        {"comment": "通知消息修订历史"},
    )

    id: Mapped[int] = mapped_column(
        "revision_id", _ID, primary_key=True, autoincrement=False, comment="雪花"
    )
    msg_id: Mapped[int] = mapped_column(_ID, comment="消息ID")
    revision: Mapped[int] = mapped_column(Integer, comment="这条记录保存的是第几版的前值")
    title_before: Mapped[str] = mapped_column(String(255))
    summary_before: Mapped[str] = mapped_column(String(500))
    body_before: Mapped[str | None] = mapped_column(_BODY, nullable=True)
    change_note: Mapped[str | None] = mapped_column(
        String(500), nullable=True, comment="修改说明，重新提醒时展示给收件人"
    )
    renotified: Mapped[bool] = mapped_column(
        Boolean, server_default="0", comment="这次修改是否重新提醒了收件人"
    )


class NotifyTask(Base):
    """到期任务。一张表兼做发件箱、延迟队列和周期任务触发器。

    **不带 tenant_id**：租户是消息的属性，不是任务的属性。relay 跨租户领取，执行时从
    payload 指向的实体取租户再 tenant_scope() 进去。

    发件箱就是 fire_at=now() 的 ingest_event —— 单独开一张 outbox 表要多一套基类选择、
    一个 claim 查询和一个卡死回收，换不来任何东西。
    """

    __tablename__ = "sys_notify_task"
    __table_args__ = (
        # ★ 幂等键。改期/重排是一条 UPSERT；不做这个，管理员改 3 次发布时间就发 3 次公告
        UniqueConstraint("dedupe_key", name="uq_sys_notify_task_dedupe"),
        # state 在最左：把 done/cancelled 挡在扫描范围外，它们占绝大多数行
        Index("ix_sys_notify_task_due", "state", "fire_at"),
        Index("ix_sys_notify_task_locked", "state", "locked_at"),
        {"comment": "通知到期任务"},
    )

    id: Mapped[int] = mapped_column(
        "task_id", _ID, primary_key=True, autoincrement=False, comment="任务ID（雪花）"
    )
    kind: Mapped[str] = mapped_column(String(40), comment="任务类型，见 TaskKind")
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSON, comment="只放引用（msg_id/delivery_id），不放渲染内容和收件人列表"
    )
    fire_at: Mapped[datetime] = mapped_column(_MS, comment="到期时间（UTC，毫秒精度）")
    state: Mapped[str] = mapped_column(String(20), server_default=TaskState.PENDING.value)
    attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, server_default="8")
    open_time: Mapped[datetime | None] = mapped_column(
        _MS, nullable=True, comment="窗口开启时刻，仅滑动折叠窗口使用"
    )
    locked_by: Mapped[str | None] = mapped_column(
        String(64), nullable=True, comment="领取者实例ID，卡死回收和排查用"
    )
    locked_at: Mapped[datetime | None] = mapped_column(_MS, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    dedupe_key: Mapped[str] = mapped_column(String(200), comment="幂等键")
    created_at: Mapped[datetime] = mapped_column(_SEC, server_default=_NOW)


class NotifyInbox(Base):
    """收件箱条目。唯一带 user_id 的表，只存状态，不存内容。

    **两个序号**，共用 NotifyCursor.next_seq 一个计数器：

        entry_seq   插入序，永不变。列表排序 + 分页 tiebreak
        change_seq  变更序，任何变更都推进。增量同步游标

    合成一列的后果：点一下已读会让这条消息跳到列表第一位（因为同步要求"任何变更都推进"，
    而列表要求"位置稳定"，两个要求相反）。

    category / intent / priority / publish_time / expire_time / collapse_key 是从
    NotifyMsg 冗余过来的 —— 它们发布后不可变，所以冗余安全，换来"按分类筛选 + 时间倒序
    分页"完全不 join。title / body **不**冗余，那些要支持改文案和撤回。
    """

    __tablename__ = "sys_notify_inbox"
    __table_args__ = (
        # 增量同步。唯一性同时防止同一用户拿到重复 change_seq
        UniqueConstraint("user_id", "change_seq", name="uq_sys_notify_inbox_change"),
        UniqueConstraint("user_id", "entry_seq", name="uq_sys_notify_inbox_entry"),
        Index("ix_sys_notify_inbox_feed", "user_id", "category", "entry_seq"),
        # 客户端分组 + 会话未读数判断
        Index("ix_sys_notify_inbox_collapse", "user_id", "collapse_key", "read_time"),
        # ★ 按 msg_id 找收件人：修订传播、撤回传播、送达统计。
        # 主键最左是 user_id，这三个操作用不上它，没有这条索引就是全表扫。
        # 带 user_id 是为了传播时能按序加锁（统一升序，避免和"标记已读"相向死锁）。
        Index("ix_sys_notify_inbox_msg", "msg_id", "user_id"),
        {"comment": "通知收件箱"},
    )

    user_id: Mapped[int] = mapped_column(_ID, primary_key=True)
    msg_id: Mapped[int] = mapped_column(_ID, primary_key=True)

    entry_seq: Mapped[int] = mapped_column(_ID, comment="插入序，永不变")
    change_seq: Mapped[int] = mapped_column(_ID, comment="变更序，任何变更都推进")

    read_time: Mapped[datetime | None] = mapped_column(_MS, nullable=True)
    action_state: Mapped[str] = mapped_column(
        String(20), server_default=ActionState.NONE.value, comment="处理态，与已读态正交"
    )
    action_time: Mapped[datetime | None] = mapped_column(_MS, nullable=True)
    dismiss_time: Mapped[datetime | None] = mapped_column(
        _MS, nullable=True, comment="用户视图移除，不删数据"
    )
    retracted: Mapped[bool] = mapped_column(
        Boolean, server_default="0", comment="消息被撤回，展示占位而非凭空消失"
    )

    # ↓ 从 NotifyMsg 冗余的不可变字段
    category: Mapped[str] = mapped_column(String(20))
    intent: Mapped[str] = mapped_column(String(20))
    priority: Mapped[str] = mapped_column(String(20))
    publish_time: Mapped[datetime] = mapped_column(_MS)
    expire_time: Mapped[datetime | None] = mapped_column(_MS, nullable=True)
    collapse_key: Mapped[str | None] = mapped_column(
        String(200), nullable=True, comment="客户端分组键；NULL 表示不分组"
    )


class NotifyCursor(Base):
    """每用户的序号分配器和计数器。

    **next_seq 全系统只有 sequence.py 能写。** 绕过它的任何 UPDATE 都会破坏
    "取号序 = 提交序 = 可见序"这条不变式，而且不会立刻出错 —— 症状是偶发丢消息。

    两个未读数：unread_count 是行数（分组头显示"12 条"），unread_thread_count 是会话数
    （徽标显示这个）。一篇被评论 12 次的文档 + 2 条独立通知 = 14 行 / 3 个会话，面板里
    只有 3 个分组，徽标显示 14 的话用户会找那 11 条去哪了。
    """

    __tablename__ = "sys_notify_cursor"
    __table_args__ = ({"comment": "通知收件箱游标与计数器"},)

    user_id: Mapped[int] = mapped_column(_ID, primary_key=True, autoincrement=False)
    next_seq: Mapped[int] = mapped_column(
        _ID, server_default="1", comment="下一个待分配序号，只有 sequence.py 能写"
    )
    unread_count: Mapped[int] = mapped_column(Integer, server_default="0", comment="未读行数")
    unread_thread_count: Mapped[int] = mapped_column(
        Integer, server_default="0", comment="未读会话数，徽标用"
    )
    pending_count: Mapped[int] = mapped_column(Integer, server_default="0", comment="待处理数")
    bcast_read_seq: Mapped[int] = mapped_column(_ID, server_default="0", comment="全员公告已读水位")
    last_digest_seq: Mapped[int] = mapped_column(
        _ID, server_default="0", comment="摘要水位（P1 用，先建列免得再迁移）"
    )
    updated_at: Mapped[datetime] = mapped_column(_SEC, server_default=_NOW)


class NotifyBcastState(Base):
    """全员公告的已读态。读扩散，惰性插入 —— 只有用户真的操作过才有行。

    10 万用户 + 1 条全员公告 = 0 行，直到有人点它。
    """

    __tablename__ = "sys_notify_bcast_state"
    __table_args__ = ({"comment": "全员公告已读态"},)

    user_id: Mapped[int] = mapped_column(_ID, primary_key=True)
    msg_id: Mapped[int] = mapped_column(_ID, primary_key=True)
    read_time: Mapped[datetime | None] = mapped_column(_MS, nullable=True)
    dismiss_time: Mapped[datetime | None] = mapped_column(_MS, nullable=True)


class NotifyDelivery(Base):
    """一次外部渠道投递。

    站内和实时推送**不进这张表**：站内的"投递"就是 NotifyInbox 那一行，实时推送是易失
    提示（丢了下次 sync 就补上）。给它们建投递记录是纯写放大。

    revision 进唯一键是必须的：消息修订后勾"重新提醒"要能重发，唯一键里没有 revision
    的话第二封邮件会撞键被 ON DUPLICATE KEY 吞掉 —— 不报错，但邮件不会发第二次，
    发布者以为通知到了。
    """

    __tablename__ = "sys_notify_delivery"
    __table_args__ = (
        UniqueConstraint(
            "msg_id", "user_id", "channel", "revision", name="uq_sys_notify_delivery_target"
        ),
        Index("ix_sys_notify_delivery_claim", "state", "next_retry_at"),
        Index("ix_sys_notify_delivery_msg", "msg_id"),
        {"comment": "通知外部渠道投递"},
    )

    id: Mapped[int] = mapped_column(
        "delivery_id", _ID, primary_key=True, autoincrement=False, comment="雪花"
    )
    msg_id: Mapped[int] = mapped_column(_ID)
    user_id: Mapped[int] = mapped_column(_ID)
    channel: Mapped[str] = mapped_column(String(20), comment="email|sms（不含 inapp）")
    revision: Mapped[int] = mapped_column(Integer, server_default="1")
    state: Mapped[str] = mapped_column(String(20), server_default=DeliveryState.PENDING.value)
    attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, server_default="5")
    next_retry_at: Mapped[datetime] = mapped_column(_SEC, server_default=_NOW)
    provider_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True, comment="邮件是 Message-ID，短信是服务商流水号"
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_SEC, server_default=_NOW)
    finish_time: Mapped[datetime | None] = mapped_column(_MS, nullable=True)


class NotifyPreference(Base):
    """渠道偏好。稀疏存储：只有用户改过的组合才有行，没行就用 rules.py 的默认矩阵。

    10 万用户不会产生 10 万 × 16 行。维度是 intent × channel，reason 维度 P1 再加。
    """

    __tablename__ = "sys_notify_preference"
    __table_args__ = ({"comment": "通知渠道偏好（只存与默认不同的项）"},)

    user_id: Mapped[int] = mapped_column(_ID, primary_key=True)
    intent: Mapped[str] = mapped_column(String(20), primary_key=True)
    channel: Mapped[str] = mapped_column(String(20), primary_key=True)
    state: Mapped[str] = mapped_column(String(20), comment="on|off|digest")
    updated_at: Mapped[datetime] = mapped_column(_SEC, server_default=_NOW)
