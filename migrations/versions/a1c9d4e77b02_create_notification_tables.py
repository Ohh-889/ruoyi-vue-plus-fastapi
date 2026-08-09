"""create notification tables

Revision ID: a1c9d4e77b02
Revises: f3b18c2a7d64
Create Date: 2026-08-08

通知模块的 9 张表。设计说明见
design/ruoyi-plus-fast/pages/notification/{schema,review,platform}.md

三个分离对应三个不同的基数，这是整个模块的地基：
    sys_notify_event   业务事实（幂等键唯一）
    sys_notify_msg     给人看的内容（一行，所以改一条发给 5000 人的公告是一条 UPDATE）
    sys_notify_inbox   用户与消息的关系（唯一带 user_id 的表，只存状态）

只有 event 和 msg 带 tenant_id。其余表要么按 user_id 访问（全局唯一），要么租户是它
指向的实体的属性。这不只是省一列 —— tests/infra/db/test_tenant.py 要求带 tenant_id
的表必须有一个以它打头的索引。

主键全部 autoincrement=False：用雪花发号（modules/notification/snowflake.py）。
开着自增的话，显式插入雪花 id 会把自增计数器顶到天上，漏传 id 时还会发出一个假的顺序号。

时间列是 DATETIME(3)。光写 DateTime() 在 MySQL 上是秒精度，而默认值是
CURRENT_TIMESTAMP，默认值只有秒精度（可接受，带默认值的列都不参与排序）。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

# revision identifiers, used by Alembic.
revision: str = "a1c9d4e77b02"
down_revision: str | Sequence[str] | None = "f3b18c2a7d64"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sys_notify_event",
        sa.Column(
            "event_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=False,
            nullable=False,
            comment="事件ID（雪花）",
        ),
        sa.Column(
            "dedupe_key",
            sa.String(length=200),
            nullable=False,
            comment="幂等键，业务方构造，如 flow.approved:1938",
        ),
        sa.Column(
            "event_type",
            sa.String(length=100),
            nullable=False,
            comment="事件类型，对应 rules.py 的规则键",
        ),
        sa.Column("payload", sa.JSON(), nullable=False, comment="事件载荷，只放引用和摘要"),
        sa.Column(
            "occurred_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            nullable=False,
            comment="业务事实发生时间（UTC）",
        ),
        sa.Column("produced_by", sa.String(length=100), nullable=False, comment="来源模块，排查用"),
        sa.Column(
            "tenant_id",
            sa.String(length=20),
            server_default="000000",
            nullable=False,
            comment="租户编号",
        ),
        sa.Column("create_dept", sa.BigInteger(), nullable=True, comment="创建部门"),
        sa.Column("create_by", sa.BigInteger(), nullable=True, comment="创建者"),
        sa.Column("update_by", sa.BigInteger(), nullable=True, comment="更新者"),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
            comment="创建时间",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
            comment="更新时间",
        ),
        sa.PrimaryKeyConstraint("event_id", name=op.f("pk_sys_notify_event")),
        sa.UniqueConstraint("tenant_id", "dedupe_key", name="uq_sys_notify_event_dedupe"),
        comment="通知事件",
    )
    op.create_index(
        "ix_sys_notify_event_tenant_type",
        "sys_notify_event",
        ["tenant_id", "event_type", "event_id"],
        unique=False,
    )

    op.create_table(
        "sys_notify_msg",
        sa.Column(
            "msg_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=False,
            nullable=False,
            comment="消息ID（雪花）",
        ),
        sa.Column(
            "event_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=True,
            comment="NULL 表示人工发布的公告",
        ),
        sa.Column("category", sa.String(length=20), nullable=False, comment="展示分组"),
        sa.Column(
            "intent", sa.String(length=20), nullable=False, comment="时间自由度：能否延迟/合并/静音"
        ),
        sa.Column(
            "priority",
            sa.String(length=20),
            server_default="normal",
            nullable=False,
            comment="优先级",
        ),
        sa.Column("title", sa.String(length=255), nullable=False, comment="标题"),
        sa.Column("summary", sa.String(length=500), nullable=False, comment="摘要"),
        sa.Column(
            "body",
            sa.Text().with_variant(mysql.LONGTEXT(), "mysql"),
            nullable=True,
            comment="详情。列表接口不查这列。写入时已净化",
        ),
        sa.Column("ref_type", sa.String(length=50), nullable=True, comment="关联业务类型"),
        sa.Column("ref_id", sa.String(length=64), nullable=True, comment="关联业务ID"),
        sa.Column("action", sa.JSON(), nullable=True, comment="{kind,label,target} 或 NULL"),
        sa.Column(
            "collapse_key",
            sa.String(length=200),
            nullable=True,
            comment="客户端分组键，冗余到 inbox 行",
        ),
        sa.Column("audience", sa.JSON(), nullable=False, comment="受众定义"),
        sa.Column("audience_size", sa.Integer(), nullable=True, comment="展开人数，发布前预览写入"),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default="draft",
            nullable=False,
            comment="草稿/待发/已发/已撤回",
        ),
        sa.Column(
            "revision",
            sa.Integer(),
            server_default="1",
            nullable=False,
            comment="乐观锁 + 投递幂等键的一部分",
        ),
        sa.Column(
            "publish_time",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            nullable=True,
        ),
        sa.Column(
            "expire_time", sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"), nullable=True
        ),
        sa.Column(
            "revoke_time", sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"), nullable=True
        ),
        sa.Column("revoke_reason", sa.String(length=500), nullable=True),
        sa.Column(
            "bcast_seq",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=True,
            comment="全员公告序号，读扩散水位用",
        ),
        sa.Column(
            "fanout_state",
            sa.String(length=20),
            server_default="pending",
            nullable=False,
            comment="扇出进度",
        ),
        sa.Column(
            "fanout_cursor",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=True,
            comment="扇出续跑游标，记到哪个 user_id",
        ),
        sa.Column(
            "tenant_id",
            sa.String(length=20),
            server_default="000000",
            nullable=False,
            comment="租户编号",
        ),
        sa.Column("create_dept", sa.BigInteger(), nullable=True, comment="创建部门"),
        sa.Column("create_by", sa.BigInteger(), nullable=True, comment="创建者"),
        sa.Column("update_by", sa.BigInteger(), nullable=True, comment="更新者"),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
            comment="创建时间",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
            comment="更新时间",
        ),
        sa.PrimaryKeyConstraint("msg_id", name=op.f("pk_sys_notify_msg")),
        sa.UniqueConstraint("tenant_id", "bcast_seq", name="uq_sys_notify_msg_bcast"),
        comment="通知消息",
    )
    op.create_index(
        "ix_sys_notify_msg_admin", "sys_notify_msg", ["tenant_id", "status", "msg_id"], unique=False
    )
    op.create_index(
        "ix_sys_notify_msg_bcast_feed",
        "sys_notify_msg",
        ["tenant_id", "status", "bcast_seq"],
        unique=False,
    )
    op.create_index("ix_sys_notify_msg_event", "sys_notify_msg", ["event_id"], unique=False)
    op.create_index(
        "ix_sys_notify_msg_fanout", "sys_notify_msg", ["fanout_state", "msg_id"], unique=False
    )

    op.create_table(
        "sys_notify_msg_revision",
        sa.Column(
            "revision_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=False,
            nullable=False,
            comment="雪花",
        ),
        sa.Column(
            "msg_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=False,
            comment="消息ID",
        ),
        sa.Column("revision", sa.Integer(), nullable=False, comment="这条记录保存的是第几版的前值"),
        sa.Column("title_before", sa.String(length=255), nullable=False),
        sa.Column("summary_before", sa.String(length=500), nullable=False),
        sa.Column("body_before", sa.Text().with_variant(mysql.LONGTEXT(), "mysql"), nullable=True),
        sa.Column(
            "change_note",
            sa.String(length=500),
            nullable=True,
            comment="修改说明，重新提醒时展示给收件人",
        ),
        sa.Column(
            "renotified",
            sa.Boolean(),
            server_default="0",
            nullable=False,
            comment="这次修改是否重新提醒了收件人",
        ),
        sa.Column("create_dept", sa.BigInteger(), nullable=True, comment="创建部门"),
        sa.Column("create_by", sa.BigInteger(), nullable=True, comment="创建者"),
        sa.Column("update_by", sa.BigInteger(), nullable=True, comment="更新者"),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
            comment="创建时间",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
            comment="更新时间",
        ),
        sa.PrimaryKeyConstraint("revision_id", name=op.f("pk_sys_notify_msg_revision")),
        sa.UniqueConstraint("msg_id", "revision", name="uq_sys_notify_msg_revision_msg"),
        comment="通知消息修订历史",
    )

    op.create_table(
        "sys_notify_task",
        sa.Column(
            "task_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=False,
            nullable=False,
            comment="任务ID（雪花）",
        ),
        sa.Column("kind", sa.String(length=40), nullable=False, comment="任务类型，见 TaskKind"),
        sa.Column(
            "payload",
            sa.JSON(),
            nullable=False,
            comment="只放引用（msg_id/delivery_id），不放渲染内容和收件人列表",
        ),
        sa.Column(
            "fire_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            nullable=False,
            comment="到期时间（UTC，毫秒精度）",
        ),
        sa.Column("state", sa.String(length=20), server_default="pending", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="8", nullable=False),
        sa.Column(
            "open_time",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            nullable=True,
            comment="窗口开启时刻，仅滑动折叠窗口使用",
        ),
        sa.Column(
            "locked_by",
            sa.String(length=64),
            nullable=True,
            comment="领取者实例ID，卡死回收和排查用",
        ),
        sa.Column(
            "locked_at", sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"), nullable=True
        ),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("dedupe_key", sa.String(length=200), nullable=False, comment="幂等键"),
        sa.Column(
            "created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False
        ),
        sa.PrimaryKeyConstraint("task_id", name=op.f("pk_sys_notify_task")),
        sa.UniqueConstraint("dedupe_key", name="uq_sys_notify_task_dedupe"),
        comment="通知到期任务",
    )
    op.create_index("ix_sys_notify_task_due", "sys_notify_task", ["state", "fire_at"], unique=False)
    op.create_index(
        "ix_sys_notify_task_locked", "sys_notify_task", ["state", "locked_at"], unique=False
    )

    op.create_table(
        "sys_notify_inbox",
        sa.Column("user_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("msg_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column(
            "entry_seq",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=False,
            comment="插入序，永不变",
        ),
        sa.Column(
            "change_seq",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=False,
            comment="变更序，任何变更都推进",
        ),
        sa.Column(
            "read_time", sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"), nullable=True
        ),
        sa.Column(
            "action_state",
            sa.String(length=20),
            server_default="none",
            nullable=False,
            comment="处理态，与已读态正交",
        ),
        sa.Column(
            "action_time", sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"), nullable=True
        ),
        sa.Column(
            "dismiss_time",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            nullable=True,
            comment="用户视图移除，不删数据",
        ),
        sa.Column(
            "retracted",
            sa.Boolean(),
            server_default="0",
            nullable=False,
            comment="消息被撤回，展示占位而非凭空消失",
        ),
        sa.Column("category", sa.String(length=20), nullable=False),
        sa.Column("intent", sa.String(length=20), nullable=False),
        sa.Column("priority", sa.String(length=20), nullable=False),
        sa.Column(
            "publish_time",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            nullable=False,
        ),
        sa.Column(
            "expire_time", sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"), nullable=True
        ),
        sa.Column(
            "collapse_key",
            sa.String(length=200),
            nullable=True,
            comment="客户端分组键；NULL 表示不分组",
        ),
        sa.PrimaryKeyConstraint("user_id", "msg_id", name=op.f("pk_sys_notify_inbox")),
        sa.UniqueConstraint("user_id", "change_seq", name="uq_sys_notify_inbox_change"),
        sa.UniqueConstraint("user_id", "entry_seq", name="uq_sys_notify_inbox_entry"),
        comment="通知收件箱",
    )
    op.create_index(
        "ix_sys_notify_inbox_collapse",
        "sys_notify_inbox",
        ["user_id", "collapse_key", "read_time"],
        unique=False,
    )
    op.create_index(
        "ix_sys_notify_inbox_feed",
        "sys_notify_inbox",
        ["user_id", "category", "entry_seq"],
        unique=False,
    )
    op.create_index(
        "ix_sys_notify_inbox_msg", "sys_notify_inbox", ["msg_id", "user_id"], unique=False
    )

    op.create_table(
        "sys_notify_cursor",
        sa.Column(
            "user_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=False,
            nullable=False,
        ),
        sa.Column(
            "next_seq",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            server_default="1",
            nullable=False,
            comment="下一个待分配序号，只有 sequence.py 能写",
        ),
        sa.Column(
            "unread_count", sa.Integer(), server_default="0", nullable=False, comment="未读行数"
        ),
        sa.Column(
            "unread_thread_count",
            sa.Integer(),
            server_default="0",
            nullable=False,
            comment="未读会话数，徽标用",
        ),
        sa.Column(
            "pending_count", sa.Integer(), server_default="0", nullable=False, comment="待处理数"
        ),
        sa.Column(
            "bcast_read_seq",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            server_default="0",
            nullable=False,
            comment="全员公告已读水位",
        ),
        sa.Column(
            "last_digest_seq",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            server_default="0",
            nullable=False,
            comment="摘要水位（P1 用，先建列免得再迁移）",
        ),
        sa.Column(
            "updated_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_sys_notify_cursor")),
        comment="通知收件箱游标与计数器",
    )

    op.create_table(
        "sys_notify_bcast_state",
        sa.Column("user_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("msg_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column(
            "read_time", sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"), nullable=True
        ),
        sa.Column(
            "dismiss_time",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            nullable=True,
        ),
        sa.PrimaryKeyConstraint("user_id", "msg_id", name=op.f("pk_sys_notify_bcast_state")),
        comment="全员公告已读态",
    )

    op.create_table(
        "sys_notify_delivery",
        sa.Column(
            "delivery_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=False,
            nullable=False,
            comment="雪花",
        ),
        sa.Column("msg_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("user_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column(
            "channel", sa.String(length=20), nullable=False, comment="email|sms（不含 inapp）"
        ),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("state", sa.String(length=20), server_default="pending", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="5", nullable=False),
        sa.Column(
            "next_retry_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "provider_id",
            sa.String(length=128),
            nullable=True,
            comment="邮件是 Message-ID，短信是服务商流水号",
        ),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False
        ),
        sa.Column(
            "finish_time", sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"), nullable=True
        ),
        sa.PrimaryKeyConstraint("delivery_id", name=op.f("pk_sys_notify_delivery")),
        sa.UniqueConstraint(
            "msg_id", "user_id", "channel", "revision", name="uq_sys_notify_delivery_target"
        ),
        comment="通知外部渠道投递",
    )
    op.create_index(
        "ix_sys_notify_delivery_claim",
        "sys_notify_delivery",
        ["state", "next_retry_at"],
        unique=False,
    )
    op.create_index("ix_sys_notify_delivery_msg", "sys_notify_delivery", ["msg_id"], unique=False)

    op.create_table(
        "sys_notify_preference",
        sa.Column("user_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("intent", sa.String(length=20), nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=False, comment="on|off|digest"),
        sa.Column(
            "updated_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False
        ),
        sa.PrimaryKeyConstraint(
            "user_id", "intent", "channel", name=op.f("pk_sys_notify_preference")
        ),
        comment="通知渠道偏好（只存与默认不同的项）",
    )


def downgrade() -> None:
    op.drop_table("sys_notify_preference")
    op.drop_index("ix_sys_notify_delivery_claim", table_name="sys_notify_delivery")
    op.drop_index("ix_sys_notify_delivery_msg", table_name="sys_notify_delivery")
    op.drop_table("sys_notify_delivery")
    op.drop_table("sys_notify_bcast_state")
    op.drop_table("sys_notify_cursor")
    op.drop_index("ix_sys_notify_inbox_collapse", table_name="sys_notify_inbox")
    op.drop_index("ix_sys_notify_inbox_feed", table_name="sys_notify_inbox")
    op.drop_index("ix_sys_notify_inbox_msg", table_name="sys_notify_inbox")
    op.drop_table("sys_notify_inbox")
    op.drop_index("ix_sys_notify_task_due", table_name="sys_notify_task")
    op.drop_index("ix_sys_notify_task_locked", table_name="sys_notify_task")
    op.drop_table("sys_notify_task")
    op.drop_table("sys_notify_msg_revision")
    op.drop_index("ix_sys_notify_msg_admin", table_name="sys_notify_msg")
    op.drop_index("ix_sys_notify_msg_bcast_feed", table_name="sys_notify_msg")
    op.drop_index("ix_sys_notify_msg_event", table_name="sys_notify_msg")
    op.drop_index("ix_sys_notify_msg_fanout", table_name="sys_notify_msg")
    op.drop_table("sys_notify_msg")
    op.drop_index("ix_sys_notify_event_tenant_type", table_name="sys_notify_event")
    op.drop_table("sys_notify_event")
