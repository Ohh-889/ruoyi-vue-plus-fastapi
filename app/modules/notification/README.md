# 通知模块

提供站内收件箱、实时更新提示和邮件投递。收件人接口在 `/notification/*`，
管理端的草稿、发布和撤回在 `/notification/msg/*`，都使用服务配置的 v1 前缀。
管理端仅开放给超级管理员。

## 投递流程

```
业务域 emit 事件 ──┐
                  ├─→ sys_notify_event（幂等）+ sys_notify_task（发件箱）  同一个事务
管理员发布公告 ────┘         │ commit
                            ↓ after_commit 唤醒
                    TaskRelay（每个 API 进程一个协程）
                            │ 领取到期行 → kiq
                            ↓ Redis Stream
                    taskiq worker（独立进程）
                            │ 扇出 · 渲染 · 发邮件
                            ↓ commit 之后
                    实时信号 {change_seq} → 客户端 sync
```

扇出将邮件写入 `sys_notify_delivery`。relay 在同一个事务里领取到期投递、增加尝试次数并写入
`deliver` 任务。临时失败会按退避时间重试，达到次数上限或遇到永久错误时进入 `dead`。
邮件渠道关闭时，新领取的投递记为 `cancelled`。撤回公告会取消该公告尚未发送的投递。

每次尝试有独立任务，旧任务重复到达时会检查投递状态和尝试次数。SMTP 已接受邮件、服务却在保存回执前
退出的情况下，任务恢复后仍有可能重复发信。

## 三个不可妥协的机制

改动这三处之前先读对应的文件头注释——它们的失败模式都是**静默的**。

| 机制 | 在哪 | 错了会怎样 |
| --- | --- | --- |
| 幂等落在唯一索引上 | `uq_sys_notify_event_dedupe`、`PK(user_id, msg_id)`、`uq_sys_notify_delivery_target` | 并发下重复通知，不可复现 |
| 每用户序号，取号序 = 提交序 = 可见序 | `sequence.py` | 偶发丢消息，无日志，排查以月计 |
| 外发晚于事务提交 | `sys_notify_task` + `relay.py` 的 `after_commit` | 事务回滚后用户收到不存在的通知 |

**`sys_notify_cursor.next_seq` 只有 `sequence.py` 能写。** 绕过它的任何 UPDATE 都会破坏
第二条，而且不会立刻出错。

## 两个序号

```
entry_seq    插入序，永不变。列表排序 + 分页 tiebreak
change_seq   变更序，任何变更都推进。增量同步游标
```

合成一列的话，点一下已读那条消息会跳到列表第一位（同步要求"任何变更都推进"，列表要求
"位置稳定"，两个要求相反）。

## 两个未读数

```
unread_count          行数    分组头显示"12 条"
unread_thread_count   会话数  ★ 徽标显示这个
```

一篇被评论 12 次的文档 + 2 条独立通知 = 14 行 / 3 个会话，而面板里按 `collapse_key` 分组
只有 3 组。徽标显示 14 的话用户会找那 11 条去哪了。

## 怎么加一种通知

在业务模块注册规则，确保 worker 进程也会导入该模块。通知模块启用后，在业务事务中调用 `emit`。

```python
from app.modules import notification as notify
from app.modules.notification.constants import Category, Channel, Intent, Reason

# 1. 规则（自己模块的 notifications.py，import 一下就注册）
from app.modules.notification.rules import (
    DeptsAudience,
    NotifyRule,
    UsersAudience,
    register,
)

register(
    NotifyRule(
        event_type="contract.expiring",
        category=Category.TASK,
        intent=Intent.ACTIONABLE,
        template="notification.generic",
        audience=lambda p: [
            UsersAudience(user_ids=[p["owner_id"]], reason=Reason.ASSIGNED),
            DeptsAudience(dept_ids=[p["dept_id"]], reason=Reason.TEAM),
        ],
        channels={Reason.ASSIGNED: (Channel.INAPP, Channel.EMAIL)},
        ref=lambda p: ("contract", str(p["contract_id"])),
    )
)

# 2. 业务代码里一行。不 commit —— 事务边界属于你的用例
await notify.emit(
    session,
    event_type="contract.expiring",
    dedupe_key=f"contract.expiring:{contract_id}:{date}",
    payload={
        "contract_id": contract_id,
        "title": "合同即将到期",
        "summary": f"请在 {date} 前确认续约安排。",
        "owner_id": owner_id,
        "dept_id": dept_id,
    },
    produced_by="contract",
)
await session.commit()  # ← 忘了这句通知会静默不发
```

**只有要一种新的受众解析方式时才需要动平台代码**（`audience.py`）——那是工程语义，
应该发版。

## 怎么加一个渠道（短信为例）

P0 只实现了邮件，但短信的类型和注册点都已就位：

1. `templates.py` 的 `SmsPayload` 已定义（模板制：`template_id + params`，不是自由文本）
2. 模板 JSON 里给 `sms` 变体填 `templateId` 和 `params`
3. 写 `channels/sms.py`，包一层现成的 `app.infra.sms.SmsSender`
4. 在 `wiring.py` 的 `build_channel_adapters()` 中注册适配器

**投递器、重试、退避、delivery 表、偏好求交一行都不用改。**

当前没有短信适配器，短信投递会标为 `cancelled`，不再重试。

## 运行

```bash
# API（含 relay 协程）
NOTIFY_ENABLED=true uv run uvicorn app.main:app --workers 4

# 后台任务
NOTIFY_ENABLED=true uv run taskiq worker app.core.taskqueue.worker:broker --workers 2
```

`NOTIFY_ENABLED` 默认 **false**。关闭时 API 不挂载通知路由，也不启动 relay 和雪花发号器。
启用前请先完成数据库迁移，确保 API 和 worker 连接同一个 MySQL 和 Redis 实例。
发送邮件需要在 worker 启用 `MAIL_ENABLED` 并配置 SMTP。实时提示依赖 WebSocket 或 SSE。

升级已有实例时，先检查 `sys_notify_delivery` 中积压的 `pending` 和 `failed` 记录。
启用通知后，relay 会把到期的历史记录一并交给 worker。

**worker 进程要用 `start_realtime(redis, subscribe=False)`**：它要往用户连接上推信号
（发布），但自己不持有任何连接（不需要订阅）。不给这个参数的话，不调就是信号静默发不出去，
调了就是每条跨实例投递在 worker 上白跑一遍然后命中 0 条。

部署前提：**MySQL 的 `time_zone` 必须是 `'+00:00'`**（项目已有要求，见
`infra/db/mixins.py`）。所有 `datetime(3)` 存 UTC，`now(3)` 依赖这个。

## 后台维护

`maintenance.py` 每小时对账未读数，每天清理已结束 30 天的任务。对账日志中 `drift` 是校正前的
累计差值。重启 API 会补排缺失或已终止的维护任务，保留已有排期。

## P0 没做的（字段先存着不用）

折叠/摘要/限流/snooze、升级阶梯、webhook 出站、设备注册表与推送撤回、trace 表、
reason 维度的偏好、外部 HTTP 摄入。

`intent`、`collapse_key`、`last_digest_seq`、`PreferenceState.DIGEST` 都已经在库里和枚举里
——这样 P1 开工时有历史数据可用，不用从零积累。特别是偏好的"摘要"档位：只给开/关两档的话，
用户只能在"太吵"和"啥都收不到"之间选，然后他会选关掉。
