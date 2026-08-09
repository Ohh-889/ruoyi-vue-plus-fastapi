"""后台任务：表做真相，taskiq 做执行，Redis 做传输。

    MySQL 表   真相      事务性入队 · 到期时间 · 可取消可改期 · 跨重启不丢
    taskiq     执行      worker 池 · 并发控制 · 即时重试 · 序列化
    Redis      传输      Stream（有消费组和 ack，worker 崩了消息重投）

**taskiq 不碰"什么时候该干"，只碰"现在把这个活干掉"。** 排期永远在表里，理由是事务性入队：

    业务事务：改公告状态 scheduled  +  broker.kiq(publish)
                  ↑ MySQL              ↑ Redis    两个存储，无法原子

    MySQL 提交成功 → Redis 入队失败 → 公告永远不发（静默）
    Redis 入队成功 → MySQL 回滚     → 发一条不存在的公告

所以必须先写表（和业务同事务），再由 relay 搬进 taskiq。**这张表躲不掉，无论用哪个队列库**
—— 有了它之后队列库只帮忙省掉 worker 循环那一段。

不使用 taskiq 的 scheduler，三个理由：它按分钟对齐轮询（重试退避是秒级）；必须恰好跑一个
进程，跑两个就重复触发（那就把选主塞回来了，而 relay 靠 SKIP LOCKED 跑几个都对）；
LabelScheduleSource 是静态标签，表达不了"这条公告改到明天 9 点了"。
"""

from app.core.taskqueue.broker import broker
from app.core.taskqueue.relay import TaskRelay, get_relay, notify_pending
from app.core.taskqueue.runtime import start_task_runners, stop_task_runners

__all__ = [
    "TaskRelay",
    "broker",
    "get_relay",
    "notify_pending",
    "start_task_runners",
    "stop_task_runners",
]
