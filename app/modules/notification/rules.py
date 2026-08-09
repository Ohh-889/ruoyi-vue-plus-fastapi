"""事件 → 消息的规则表，以及渠道偏好的默认矩阵。

规则是**类型化的数据**，不是 YAML：

- mypy 抓拼错的 reason、漏掉的字段、类型不对的 window
- `Watchers` 这类受众声明能跳转定义，改签名时所有用处立刻报错
- `when` 是真 Python，不用自己发明、文档化、调试一门表达式语言（这是省掉的最大一块）
- Pydantic/dataclass 在 import 期就校验，启动就炸，不是某条消息触发时才炸

代价是改规则要发版。这恰好是对的：**运营能改的（文案、渠道开关、阈值）配置化，工程语义
（受众怎么算、事件怎么解析）留在代码里。** 受众怎么算就是工程语义。

三层要分开存，别混在一个文件里：

    规则（本文件）        工程改，发版生效
    文案（templates.py）  运营改，文件做基线 + 库做覆盖层
    开关/阈值            运维改，秒级生效（P1：库里一张表 + 缓存）

混在一起的具体后果：改一个错别字要走发版流程，而 kill switch 又必须不发版就生效 ——
这两个需求在同一个文件里没法同时满足。

# 怎么加一条规则

业务团队在**自己的模块里**写三样东西，平台代码一行不用动：

    # 1. 事件契约（自己模块的 events.py）
    class ContractExpiring(BaseModel):
        contract_id: int
        contract_name: str
        days_left: int
        owner_id: int
        dept_id: int

    # 2. 规则
    NotifyRule(
        event_type="contract.expiring",
        category=Category.TASK,
        intent=Intent.ACTIONABLE,
        priority=Priority.NORMAL,
        audience=lambda p: [
            UsersAudience(user_ids=[p["owner_id"]], reason=Reason.ASSIGNED),
            DeptsAudience(dept_ids=[p["dept_id"]], reason=Reason.TEAM),
        ],
        template="contract.expiring",
        channels={Reason.ASSIGNED: (Channel.INAPP, Channel.EMAIL)},
    )

    # 3. 文案 → templates/ 下的 JSON

然后业务代码里一行 `await notify.emit(session, ...)`。

唯一需要平台改代码的情况：要一种**新的受众解析方式**（audience.py 里没有的）。那确实
应该发版 —— 它是工程语义。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.modules.notification.constants import (
    Category,
    Channel,
    Intent,
    Reason,
    Urgency,
)

# --- 受众声明 ---------------------------------------------------------------
# 每一项带 reason：同一个事件，"评论里 @ 了我"和"我只是这个部门的人"要走不同待遇。
# 没有 reason 的话这两件事只能共用一套策略，结果一定是要么太吵要么漏掉重要的。


@dataclass(frozen=True, slots=True)
class UsersAudience:
    """点名给定用户。仍然会过滤停用和已删除的账号。"""

    user_ids: Sequence[int]
    reason: Reason = Reason.DIRECT


@dataclass(frozen=True, slots=True)
class RolesAudience:
    """按角色。一个用户有多个命中角色时只算一次。"""

    role_ids: Sequence[int]
    reason: Reason = Reason.TEAM


@dataclass(frozen=True, slots=True)
class DeptsAudience:
    """按部门。include_children 走 sys_dept.ancestors，一条 SQL 出整棵子树。"""

    dept_ids: Sequence[int]
    include_children: bool = True
    reason: Reason = Reason.TEAM


@dataclass(frozen=True, slots=True)
class AllAudience:
    """本租户全员。

    **只有这一种走读扩散**（不写收件箱行，查询时按水位算）。理由：那时"这条是否命中我"
    恒真，谓词消失，未读数一条便宜 SQL 就出来。允许 roles/depts 读扩散会引入"用户换部门
    后历史公告可见性"这个说不清的死结，而部门调整是常规操作。
    """

    reason: Reason = Reason.BROADCAST


AudienceSpec = UsersAudience | RolesAudience | DeptsAudience | AllAudience


@dataclass(frozen=True, slots=True)
class NotifyRule:
    """一种事件如何变成消息。"""

    event_type: str
    category: Category
    intent: Intent
    template: str

    # 从事件载荷算受众。是函数而不是静态声明，因为收件人几乎总是从载荷里来
    # （owner_id、dept_id、mentioned_user_ids）。
    audience: Callable[[Mapping[str, Any]], Sequence[AudienceSpec]]

    priority: str = "normal"
    # 按 reason 分别设紧急度。"*" 是兜底。
    urgency: Mapping[Reason | str, Urgency] = field(default_factory=lambda: {"*": Urgency.NORMAL})
    # 系统建议的渠道，最终要和用户偏好求交（preferences 层只能收窄不能放宽）。
    channels: Mapping[Reason | str, Sequence[Channel]] = field(
        default_factory=lambda: {"*": (Channel.INAPP,)}
    )
    # 用户不可关闭的渠道。security 类走这里 —— 哪些渠道不能关是**系统策略**，
    # 必须服务端说，前端只读取并置灰，不硬编码。
    locked_channels: Mapping[Reason | str, Sequence[Channel]] = field(default_factory=dict)

    # 从载荷提取业务对象坐标，让通知能跳回去，也让处理态能被业务系统回写。
    ref: Callable[[Mapping[str, Any]], tuple[str, str] | None] | None = None
    # 客户端分组键。同一对象的多次变化折叠成一组展示。
    collapse_key: Callable[[Mapping[str, Any]], str | None] | None = None
    # 前置条件。返回 False 表示这个事件不产生通知。
    when: Callable[[Mapping[str, Any]], bool] | None = None

    def urgency_for(self, reason: Reason) -> Urgency:
        return self.urgency.get(reason) or self.urgency.get("*") or Urgency.NORMAL

    def channels_for(self, reason: Reason) -> tuple[Channel, ...]:
        found = self.channels.get(reason) or self.channels.get("*") or (Channel.INAPP,)
        # 站内永远在里面：它是唯一真相，已读态得有地方存。策略层只能决定外发渠道。
        return tuple(dict.fromkeys((Channel.INAPP, *found)))

    def locked_for(self, reason: Reason) -> frozenset[Channel]:
        found = self.locked_channels.get(reason) or self.locked_channels.get("*") or ()
        return frozenset((Channel.INAPP, *found))


# --- 注册表 -----------------------------------------------------------------

_RULES: dict[str, NotifyRule] = {}


def register(rule: NotifyRule) -> NotifyRule:
    """登记一条规则。重复登记同一个 event_type 直接炸。

    静默覆盖的后果是"两个模块都以为自己的规则生效了"，而生效的是 import 顺序靠后那个 ——
    import 顺序不是任何人会去推理的东西。
    """
    if rule.event_type in _RULES:
        raise ValueError(f"事件类型 {rule.event_type} 已经登记过规则了")
    _RULES[rule.event_type] = rule
    return rule


def rule_for(event_type: str) -> NotifyRule | None:
    """取规则，没登记返回 None。

    返回 None 而不是抛：事件已经幂等落库了，为一个还没配规则的事件让整个摄入失败，
    会让业务方的写入路径挂在通知模块上。摄入照常成功，任务处理时记一条 warning 结束。
    """
    return _RULES.get(event_type)


def registered_event_types() -> tuple[str, ...]:
    """给"通知目录"接口用：从规则表生成人类可读的清单。

    生成的目录严格优于手写清单，因为它不会和实现脱节 —— 手写的三个月后一定有几条对不上，
    而且没人知道哪条是对的。
    """
    return tuple(sorted(_RULES))


def clear_rules() -> None:
    """测试用：清空注册表。"""
    _RULES.clear()


# --- 渠道偏好的默认矩阵 -------------------------------------------------------
# 维度是 intent × channel。用户偏好表（sys_notify_preference）是**稀疏**的：只存与
# 这张表不同的项，10 万用户不会产生 10 万 × 6 行。
#
# 三档而不是两档：DIGEST 不是"关"，它是"别实时打扰我，攒起来一天发一次"。只给开/关两档
# 的系统，用户只能在"太吵"和"啥都收不到"之间选，然后他会选关掉，那就永久失去这个渠道了。
# （P0 不实现摘要投递，但档位先存在，否则 P1 加摘要时偏好里没有它的位置。）

DEFAULT_PREFERENCES: Mapping[Intent, Mapping[Channel, str]] = {
    Intent.TRANSACTIONAL: {Channel.INAPP: "on", Channel.EMAIL: "on", Channel.SMS: "off"},
    Intent.ACTIONABLE: {Channel.INAPP: "on", Channel.EMAIL: "on", Channel.SMS: "off"},
    Intent.INFORMATIONAL: {Channel.INAPP: "on", Channel.EMAIL: "off", Channel.SMS: "off"},
    Intent.ALERTING: {Channel.INAPP: "on", Channel.EMAIL: "on", Channel.SMS: "off"},
}

# 用户不可关闭的组合。security 分类的站内和邮件不可关 —— 这是系统策略。
#
# 放在后端而不是前端灰一个开关：前端硬编码的话，两边对不上时用户能关掉一个"其实关不掉"
# 的渠道，然后抱怨设置没生效。接口把 locked 列表回给前端，前端只负责置灰。
LOCKED_CHANNELS: Mapping[Intent, frozenset[Channel]] = {
    Intent.TRANSACTIONAL: frozenset({Channel.INAPP, Channel.EMAIL}),
    Intent.ACTIONABLE: frozenset({Channel.INAPP}),
    Intent.INFORMATIONAL: frozenset({Channel.INAPP}),
    Intent.ALERTING: frozenset({Channel.INAPP}),
}
