"""通知模块的固定取值。

三条**正交**的轴是这个模块所有分支的输入参数，别把它们合并成一个 type 字段：

    intent   这条能不能被推迟、合并、静音    → 决定疲劳控制有多大自由度
    reason   我为什么在收件人列表里          → 决定偏好怎么解析
    urgency  多快必须到达                   → 决定走哪些渠道

现实里 `alerting + team + urgent`（生产服务挂了，发给团队，要升级）这种组合表达不了，
如果只有一个 type。而三者各自驱动不同的下游：intent 驱动折叠，reason 驱动偏好，
urgency 驱动渠道选择。合并之后每个下游都要写 if。

`category` 是第四个维度但它只管展示分组（Tab、图标、颜色），不参与任何投递决策。
视觉映射表在前端，后端只给语义 —— 加一种展示形态不该动后端枚举。
"""

from __future__ import annotations

from enum import StrEnum


class Category(StrEnum):
    """展示分组。前端按它决定 Tab、图标和颜色，后端不解释。"""

    TASK = "task"
    ANNOUNCEMENT = "announcement"
    MESSAGE = "message"
    EVENT = "event"
    ALERT = "alert"
    SECURITY = "security"


class Intent(StrEnum):
    """这条消息在时间上有多大自由度。折叠、摘要、限流都看它。"""

    # 不可延迟、不可合并、不可静音。支付结果、密码已修改、异地登录。
    # 注意：验证码不走通知平台，它有独立模块（modules/smscode、modules/emailcode）——
    # 验证码进通知中心是没有意义的，用完即废。
    TRANSACTIONAL = "transactional"
    # 需要用户做事。可以合并，不能丢。审批待办、待确认。
    ACTIONABLE = "actionable"
    # 仅供知悉。可合并、可摘要、可静音。评论、状态变化。
    INFORMATIONAL = "informational"
    # 异常。不可合并（每一条都是独立事实），需要升级路径。任务失败、服务异常。
    ALERTING = "alerting"


class Urgency(StrEnum):
    """多快必须到达。决定渠道选择，P1 还会决定升级阶梯。"""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    CRITICAL = "critical"


class Reason(StrEnum):
    """我为什么收到这条。

    取值照搬 GitHub Notifications API 的 reason —— 那套语义被验证过，而且用户对
    "有人 @ 我"和"我订阅的东西变了"该有不同待遇这件事有直觉。

    同一用户被多个解析器命中时取优先级最高的那个，见 REASON_PRIORITY。
    """

    # 直接指向我：@我、指派给我、发给我的私信
    DIRECT = "direct"
    # 我是这个对象的负责人
    ASSIGNED = "assigned"
    # 我是这个对象的创建者
    AUTHOR = "author"
    # 我订阅了这个对象（P1，需要 subscription 表）
    WATCHING = "watching"
    # 我所在的组/部门被指向
    TEAM = "team"
    # 全员/角色广播
    BROADCAST = "broadcast"
    # 系统强制（安全、合规），用户关不掉
    SYSTEM = "system"


# 越小越优先。同一个人被 mentions() 和 watchers() 同时命中时，他收到的是 direct 那份待遇。
#
# 这张表是平台常量，不可配置：它是 Reason 语义的一部分。做成配置项会让"为什么这条按
# watching 处理"变成要去查配置的问题。
REASON_PRIORITY: dict[Reason, int] = {
    Reason.SYSTEM: 0,
    Reason.DIRECT: 1,
    Reason.ASSIGNED: 2,
    Reason.AUTHOR: 3,
    Reason.TEAM: 4,
    Reason.WATCHING: 5,
    Reason.BROADCAST: 6,
}


class Channel(StrEnum):
    """投递渠道。

    INAPP 不在 sys_notify_delivery 里 —— 站内的"投递"就是收件箱那一行本身，
    实时推送是易失提示（丢了下次 sync 就补上）。给它们建投递记录是纯写放大。
    """

    INAPP = "inapp"
    EMAIL = "email"
    SMS = "sms"


# 外部渠道：需要投递记录、重试和回执的那些。
EXTERNAL_CHANNELS = frozenset({Channel.EMAIL, Channel.SMS})


class AudienceKind(StrEnum):
    """受众类型。

    ALL 走读扩散（不写收件箱行，查询时按水位算），其余一律写扩散。
    只让 ALL 读扩散的理由：那时"这条是否命中我"恒真，谓词消失，未读数一条便宜 SQL
    就出来。允许 roles/depts 读扩散会引入"用户换部门后历史公告可见性"这个说不清的
    死结，而部门调整是常规操作。
    """

    USERS = "users"
    ROLES = "roles"
    DEPTS = "depts"
    ALL = "all"


class MsgStatus(StrEnum):
    """消息生命周期。撤回是状态不是删除：历史和审计都要留。"""

    DRAFT = "draft"
    SCHEDULED = "scheduled"
    PUBLISHED = "published"
    REVOKED = "revoked"


class FanoutState(StrEnum):
    RUNNING = "running"
    PENDING = "pending"
    DONE = "done"


class ActionState(StrEnum):
    """处理态，和已读态**正交**。

    不要串成 未读→已读→处理中→已处理 一条线。反例很直接：审批待办推给我，我在审批
    系统里直接批了，通知从没被点开过 —— 那是"已处理 + 未读"。串成一条线的话，要么强行
    标已读（未读数不准），要么它永远卡在未读（用户困惑）。

    NONE 表示这条不需要处理。过期是**派生态**不落库：action_state='pending' 且
    expire_time < now() 就是过期待办，查询时算，不跑定时任务改状态。
    """

    NONE = "none"
    PENDING = "pending"
    DONE = "done"
    CANCELLED = "cancelled"


class TaskKind(StrEnum):
    """到期任务的类型。一张表兼做发件箱、延迟队列和周期任务触发器。

    发件箱就是 fire_at=now() 的 INGEST_EVENT —— 单独一张 outbox 表要多一套基类选择、
    一个 claim 查询和一个卡死回收，没必要。
    """

    # 业务事务里写的那一行：把事件变成消息并触发扇出
    INGEST_EVENT = "ingest_event"
    # 分块扇出，可重入
    FANOUT = "fanout"
    # 一条外部渠道投递
    DELIVER = "deliver"
    # 定时公告到点发布
    PUBLISH = "publish"
    # 修订/撤回后分块推进 change_seq
    PROPAGATE = "propagate"
    # 计数器对账（周期，自我重排）
    RECONCILE = "reconcile"
    # 卡死回收 + 过期清理（周期，自我重排）
    SWEEP = "sweep"


class TaskState(StrEnum):
    """任务状态。

    SENT 是 taskiq 特有的一档：已经 kiq 出去但还没执行完。区分 SENT 和 DONE 让
    "卡在队列里"和"执行中崩了"能分开排查，也让卡死回收知道该重置哪些。
    """

    PENDING = "pending"
    SENT = "sent"
    DONE = "done"
    CANCELLED = "cancelled"
    DEAD = "dead"


class DeliveryState(StrEnum):
    PENDING = "pending"
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"
    CANCELLED = "cancelled"
    DEAD = "dead"


class PreferenceState(StrEnum):
    """偏好开关的三档。

    DIGEST 不是"关"—— 它是"别实时打扰我，攒起来一天发一次"。只给开/关两档的系统，
    用户只能在"太吵"和"啥都收不到"之间选，然后他会选关掉，那就永久失去这个渠道了。
    （P0 不实现摘要投递，但这个档位先存在，否则 P1 加摘要时用户偏好里没有它的位置。）
    """

    ON = "on"
    OFF = "off"
    DIGEST = "digest"


# 实时信号的消息类型。命名跟项目约定的 `模块.资源.动作` 三级。
#
# 载荷只有一个 change_seq —— 客户端拿它和自己的 lastCursor 比，大了就去 sync。
# 不带消息内容是刻意的：带了就要处理多连接重复、顺序不一致、某条连接漏了三种情况，
# 而只推序号的话这三个问题都不存在（同一用户的多个标签页/多设备收到同一个数，
# 各自比对各自 sync，结果一致）。
INBOX_CHANGED = "notification.inbox.changed"

# 每块扇出多少人。500 是权衡：块太小则事务和往返开销占比高，太大则一个事务里
# 锁 N 个游标行的时间变长，和并发的"标记已读"撞上的概率上升。
FANOUT_CHUNK = 500

# 写扩散人数上限。超过就拒绝发布，提示改用全员公告（读扩散）。
# 到 1000 已经要分 2 块跑，再多就该问"这是不是其实该发给所有人"。
WRITE_FANOUT_LIMIT = 1000

# sync 一次最多返回多少条变更，以及落后多少就让客户端全量重载。
SYNC_PAGE_SIZE = 200
SYNC_TRUNCATE_THRESHOLD = 1000

# 标题、摘要的列宽，和建表一致。改一个要两处一起改。
TITLE_MAX_LENGTH = 255
SUMMARY_MAX_LENGTH = 500
# 正文上限。列是 LONGTEXT 存得下 4GB，但接口不该收：一次请求就能把内存和带宽吃满。
BODY_MAX_LENGTH = 65535
