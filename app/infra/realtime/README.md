# realtime

实时推送内核。WebSocket 和 SSE 共用的一切都在这里：连接注册表、单连接的出站通道和背压、
跨实例转发、消息信封，以及业务代码用的三个发送入口。

两种传输各自的部分在 `app/infra/websocket/` 和 `app/infra/sse/`，它们和这个包的接触面只有
一个 `ConnectionSink`（怎么把一段文本交出去、怎么关闭）。

## 业务代码只需要知道三行

```python
from app.infra.realtime import send_to_all, send_to_user, send_to_users

await send_to_user(7, {"title": "任务处理完成"}, message_type="task.export.completed")
await send_to_users([7, 8], {...}, message_type="task.export.completed")
await send_to_all({...}, message_type="notice.announcement.published", tenant_id=tenant_id)
```

不需要拿连接对象，也不需要知道对方连的是 WebSocket 还是 SSE。返回值是**本进程**投出去的
连接数，其他实例上投了几条这边不知道也不等。

`message_type` 必填，命名规则和它为什么必填见下面「协议」一节。

用例里最好不要写死类型：把 `message_type` 绑在装配处，用例只说"投给这些人"。现成范例是
`app/modules/message/dependencies.py` 的 `_publish_direct`，`service.py` 里因此一个消息
类型都没有，换传输或者改类型名不用动业务规则。

## 文件

| 文件 | 职责 |
|---|---|
| `registry.py` | 连接注册表。谁在线、消息发给哪些连接 |
| `connection.py` | 单连接的出站队列、背压判定、写协程，以及 `ConnectionSink` 端口 |
| `models.py` | 下行信封（`encode_message` / `encode_ready`）、跨实例投递命令 |
| `session.py` | 长连接期间复核登录状态的最小契约（`RealtimePrincipal` / `SessionValidator`） |
| `inbound.py` | 上行信封 `InboundCommand`、处理端口 `InboundHandler`、回执 `Reply` |
| `dispatcher.py` | 上行消息按 `type` 找处理器的路由表 |
| `broker.py` | Redis Pub/Sub：订阅投递频道，把别的实例的投递指令投给本机连接 |
| `runtime.py` | 单例装配、lifespan 启停、三个发送入口 |
| `constants.py` | 协议消息类型、关闭码、默认 channel |

---

## 一条连接进来会发生什么

以 WebSocket 为例，SSE 除了第 5 步之后没有收消息循环之外完全一样。

```
浏览器
  │  ws://…/resource/websocket?Authorization=<token>&clientid=<id>
  ▼
app/api/websocket.py  websocket_endpoint()
  │
  │ 1. allowed_origin()        Origin 不在白名单 → 先 accept 再关 1008
  │ 2. credential()            取 token，请求头优先于查询参数
  │ 3. resolve_for_connection() 查 redis 会话、核 clientid
  │                             失败 → 先 accept 再关 1008 / 1011
  │ 4. principal(session)      AuthSession → RealtimePrincipal
  ▼
app/infra/websocket/handler.py  handle_websocket()
  │
  │ 5. registry.connect(WebSocketSink(ws), …)
  │      ├─ sink.open()             ← WebSocket 在这里才 accept
  │      ├─ ManagedConnection(...)  ← 自己生成 connection_id
  │      ├─ connection.start()      ← 起写协程
  │      └─ _connections[user_id][connection_id] = connection
  │
  │ 6. 发 ready 事件（code 0001），前端收到它才算连上
  │
  │ 7. 进消息循环，每轮做三件事：
  │      ├─ 令牌到点了吗          → 关 4001「登录已过期」
  │      ├─ 该复核会话了吗（60s） → 关 4001「令牌已轮换」/ 1008「登录状态已失效」
  │      └─ 等一条上行消息        → 见下文「收到消息怎么处理」
  ▼
  finally: registry.disconnect(connection)   ← 无论怎么退出都会摘掉
```

握手被拒时**先 accept 再发关闭帧**。accept 之前 close，服务器只能把握手降级成 HTTP 403，
浏览器的 `onclose` 一律拿到 1006，认证失败和网络断线区分不出来。代价是未认证连接会短暂
建立一次。

因为这个设计，**`onopen` 不能用来判断连上没有** —— 认证失败时它照样触发。前端要把"已连接"
挂在第 6 步那条 ready 上。

## 注册表长什么样

```python
# registry.py
self._connections: dict[int, dict[str, ManagedConnection]] = {}
#                       ^user_id   ^connection_id
```

用户 7 同时挂着一条 WebSocket 和一条 SSE 时：

```python
{
  7: {
    "a3f1c8…": ManagedConnection(transport="websocket", sink=WebSocketSink(ws),  …),
    "b82d40…": ManagedConnection(transport="sse",       sink=SseSink(),          …),
  }
}
```

几个刻意的决定：

**分两层，第二层按 `connection_id` 索引。** `connection_id` 由连接自己生成
（`connection.py` 里 `field(init=False)` 的那个 uuid4），不由调用方指定。这样 `disconnect`
能精确删除那一条，旧连接的清理回调不会误删刚建立的新连接。

**一个用户允许多条连接。** 多设备、多标签页、两种传输并存都是正常的。

**`transport` 只是标签。** 它进日志和写协程的名字，**不参与寻址**。投递永远是"发给用户 7"，
落到他实际存在的连接上；没连 WebSocket 就自然只到 SSE。所以没有"发给某一种传输"这个操作。

**`tenant_id` 记在连接上。** 群发按它过滤，`connect()` 里这个参数没有默认值 —— 漏传会让这
条连接收不到本租户的群发，而那种漏投不报错，只表现为"有的人收得到有的人收不到"。

**锁只护字典，不覆盖发送。** 发送前先 `_snapshot` 拷一份列表，然后在锁外并发发。持锁发送
会让一条慢客户端堵住进程里所有的连接登记和摘除。代价是可能发给一条刚断开的连接，那条会以
异常结束，由 `_send` 顺手清理。

每条连接自己持有出站队列、写协程、积压字节数和关闭标记，运行时完全独立：一条 SSE 被判成
慢客户端踢掉，同一个用户的 WebSocket 照常活着。

### 内存

实测每条连接 Python 侧约 5 KB（含写协程），`WebSocketSink` 只占 40 字节。真正的预算是
每连接的出站缓冲上限 `WEBSOCKET_OUTBOUND_BUFFER_SIZE`（默认 64000 字节），它是全部 Python
对象的十几倍。要调容量就调那个和 `WEBSOCKET_OUTBOUND_QUEUE_SIZE`。

---

## 协议

WebSocket 和 SSE 共用一套信封。三类消息，形状只差一个字段：

```jsonc
// 上行 Command（客户端 → 服务端，只有 WebSocket 有）
{ "id": "c_001", "type": "chat.message.send", "data": { "content": "你好" } }

// 下行 Result（对某一次上行的回执）
{ "msg_id": "…", "type": "chat.message.send.result", "request_id": "c_001",
  "code": "0000", "msg": "ok", "data": { "message_id": "90001" } }

// 下行 Event（服务端主动推的，没有 request_id）
{ "msg_id": "…", "type": "chat.message.created", "request_id": null,
  "code": "0000", "msg": "ok", "data": { … } }
```

`code` / `msg` / `data` 就是 HTTP 那套信封，同一个错误换个传输不换说法。

**`type` 命名统一是 `模块.资源.动作` 三级。** 两级在模块多起来之后一定撞名（谁都有
`create`），而撞名的表现是前端把两个模块的消息当成同一种处理。

**回执的 type 是命令的 type 加 `.result`**，由传输层统一拼，处理器不用各自声明 —— 让每个
处理器自己写一遍的话，总会有一个写成别的形状。

**`request_id` 是客户端给的 `id` 原样带回。** 没有它，客户端并发发两条命令时对不上哪条
回执是哪条命令的：服务端并不保证按发送顺序回。服务端主动推的事件没有它。

协议自己的三个类型在 `constants.py`：`system.connection.ready`（连接就绪）、
`system.connection.closed`（SSE 的关闭事件）、`system.message.error`（上行被拒）。
业务类型由各模块自己定，**这里不留一张全局类型表** —— 那会变成谁都不敢删的文件，也把各
模块的发版绑死。

心跳走纯文本 `ping` / `pong`，不套信封：套一层 JSON 只是白烧带宽和解析。SSE 那边心跳是
一行注释 `: ping`，客户端业务层根本看不到。

### SSE 的 `event:` 用不用业务类型

不用。SSE 上业务消息一律是 `event: message`，类型在 data 那个信封的 `type` 里。

用 `event:` 的话，SSE 那条连接得把已经编码好的信封解回来读一次 type，而「一条消息只编码
一次」正是所有连接和所有实例拿到同一个 `msg_id`、前端能去重的前提。代价是前端不能用
`addEventListener("chat.message.created")` 分事件，换来的是 WebSocket 和 SSE 共用同一段
分支代码。

`ready` 和 `close` 仍有自己的事件名，前端的 `onmessage` 因此不用先分辨"这条是不是协议
消息"。

---

## 收到消息怎么处理

只有 WebSocket 有上行，SSE 协议上就是单向的。

```
websocket.receive()
  │
  ├─ websocket.disconnect  → 抛 WebSocketDisconnect，走 finally 摘连接
  ├─ 二进制帧              → 忽略，记 debug，连接不动
  └─ 文本帧
       ├─ 超过 max_message_size → 记警告，关 1009，停止接收
       ├─ 正好是 "ping"          → 回纯文本 "pong"
       ├─ 不是带 type 的 JSON 对象 → 回 400 信封，连接继续
       └─ 解析成 InboundCommand
            │
            └─ dispatcher.dispatch(InboundMessage(...))
                   │  按 type 找处理器，处理器由各业务模块在启动时登记
                   │
                   ├─ 正常          → 由处理器决定回不回话（用 message.reply）
                   ├─ type 没人认领  → 回 400「不支持的消息类型」，**连接继续**
                   ├─ 业务异常      → 处理器自己转成信封回话，连接继续
                   └─ 没接住的异常  → 记 exception，回 500 信封，**连接继续**
```

**上行只在收到它的那个实例上处理。** 别的实例看不到这条消息，也不需要看到：要让别人收到东西
是投递的事，走 `send_to_users`，那条路自己会跨实例转发。

后三条都不断连接是刻意的：一条消息处理失败就断连接的话，前端会当成网络故障进入重连退避，
而真正的原因只在服务端日志里；而且前端通常同时挂着通知和别的能力，为一条发错的消息把整条
连接踢掉是过度反应。

`InboundMessage` 带 `reply`，只发回**这一条**连接。要发给别人得走 `send_to_users`，那是另一
件事，得先过授权 —— 这个包不做授权，规则在 `app/modules/message`。

### 加一种上行能力

传输层一行不用改：

```python
# 你的模块里
async def handle_read(message: InboundMessage) -> None:
    ...
    await message.reply({"ok": True})  # → chat.message.read.result


# 装配处，启动时调一次
dispatcher.register("chat.message.read", handle_read)
```

同一个 type 登记两次直接抛 `DuplicateHandler`。不这么做的话，哪个处理器生效取决于 import
顺序，改个 import 就换了一套行为，而且不报错。

处理器是 WebSocket 世界里的 controller：解 data、开数据层上下文、调用例、把结果和异常转成
回执。**业务规则不在处理器里**，在用例里 —— 这样同一个用例 HTTP 也能调。

### 两个坑

- 上行处理跑在这个接收循环里，`await` 期间这条连接不收新消息、也不做会话复核。规则里出现
  慢查询要改成投队列。
- 长连接不是请求，`get_current_session` 那条路上的租户 / 审计上下文填充不会执行。处理方要
  自己开 `tenant_scope()` + `operator_scope()`。同理，**不要用 `Depends` 往 WebSocket 端点上
  注会话**：WS 的依赖在连接建立时解析一次，会话会跟着连接活几个小时，几十条长连接就能耗光
  连接池。需要查库时自己开短会话（`app/modules/message/dependencies.py` 的 `_SuperAdminGate`
  就是这么做的）。

---

## 怎么发消息

```
业务代码  await send_to_user(7, {...}, message_type="chat.message.created")
  │
  ▼ runtime.py send_to_users()
  │
  │ 1. 去重且保序（dict.fromkeys）
  │ 2. encode_message(message_type, data)  ← 只调一次！msg_id 在这里生成
  │
  ├──▶ 3. 本机：registry.send_to_user(7, message) 并发发给用户 7 的每条连接
  │         │
  │         ▼ ManagedConnection.send_text()
  │         │  ├─ 队列满 / 积压超上限 → 抛 OutboundBufferFull，_send 清理掉这条连接
  │         │  └─ 入队，等写协程真的发出去才返回
  │         ▼ 写协程 _write_messages()
  │         └─ sink.send_text() → WebSocket 帧 / SSE 事件
  │
  └──▶ 4. 跨实例：broker.publish(RealtimeDelivery(source=本机id, message=同一个字符串))
            │
            ▼ 其他实例的 broker._listen()
            ├─ source == 自己 → 跳过（本机第 3 步已经发过了）
            └─ 否则 registry.send_to_user(...) 投给它们自己的连接
```

### 只编码一次，这很重要

`encode_message` 在第 2 步调一次，产出的字符串被原样发给每条连接、也原样塞进跨实例消息。
所以信封里那个 `msg_id` 在**所有连接、所有传输、所有实例上是同一个**。

前端为不同用途同时挂两种传输时，一次投递会同时落到两条连接上（注册表按人找连接），前端靠
`msg_id` 认出重复的丢掉。谁把这里改成每条连接各编码一遍，`msg_id` 就变成多个，前端去重
立刻失效。

### 去重靠 source，不靠"只发本机没有的"

redis pub/sub 的发布者一定会收到自己发的消息。这里的做法是无条件发布全部收件人，订阅端
按 `source` 跳过自己的回环。

RuoYi 走的是另一条路：只发布本机没有 session 的那些 userId，发布者收到回环时那些 key 在
本机都不存在，于是什么都不做。那个做法隐含"本机有这个用户 ⇒ 别的实例上没有"，而同一个
用户完全可以在两个实例上各有一条连接（两台设备、负载均衡打到不同机器），这时另一边永远
收不到。所以这里没有抄。

代价是所有收件人都在本机时也会白走一次 redis publish。

### 群发

`send_to_all(data)` 不带 `tenant_id` 就是**所有租户都收得到**。多租户部署里发业务内容必须
带上，否则 A 租户的东西会推到 B 租户的人面前。不带只适用于停机维护这类本来就要通知所有人
的运维公告。

### 投递保证

Redis Pub/Sub 是**在线、至多一次**：不存离线消息、不重放、不保证顺序。必须送达的通知要先
落库，再用推送提醒前端刷新。

---

## 日志：什么时候会打出什么

`app` logger 在 `main.py` 里设成 INFO（根 logger 保持 WARNING，免得第三方库刷屏），所以下面
标 INFO 的直接就能在控制台看到。

| 时机 | 级别 | logger |
|---|---|---|
| 启动，订阅建立（带两个频道全名） | INFO | `broker` + `runtime` |
| 启动，但关掉了跨实例转发 | **WARNING** | `runtime` |
| 启动，但两种传输都没开 | INFO | `runtime` |
| 连接建立（带该用户当前连接数） | INFO | `websocket.handler` / `sse.handler` |
| 连接断开（带该用户剩余数和本机总数） | INFO | 同上 |
| 收到上行文本消息（只记字节数） | INFO | `websocket.handler` |
| 上行消息形状不对 / type 没人认领 | INFO | `websocket.handler` |
| 定向投递结果（带 type、本机命中几条、转没转发） | INFO | `runtime` |
| 群发结果（租户范围、命中几条） | INFO | `runtime` |
| 收到跨实例投递（带来源实例、命中几条） | INFO | `broker` |
| 服务端主动关闭连接（令牌过期 / 轮换 / 登出各一条） | INFO | 两个 handler |
| 消息超过大小限制 | WARNING | `websocket.handler` |
| 慢客户端被踢、发送异常、订阅任务挂掉 | WARNING / ERROR | `registry` / `connection` / `broker` |
| 停止（带关掉了多少条连接） | INFO | `runtime` + `broker` |

**心跳是 DEBUG**，因为每条连接每几十秒来一次，记成 INFO 会把真正的业务消息淹掉。跳过自己的
回环消息、会话复核通过、忽略二进制帧也是 DEBUG，同理。要看这些：

```bash
LOG_LEVEL=DEBUG uv run uvicorn app.main:app --reload
```

`uvicorn --log-level debug` **不管用**，它只配 `uvicorn.*` 那几个 logger，业务日志这一档由
`LOG_LEVEL` 说了算。

只想让某一个包更吵（或者更安静）的话，在代码里单独调：

```python
logging.getLogger("app.infra.realtime.runtime").setLevel(logging.WARNING)  # 投递日志太吵
```

排查「前端没收到消息」的顺序：

1. 有没有「连接建立」？没有就是握手挂了，看关闭码那张表。
2. 「定向投递」里 `本机命中=0` 吗？是的话这个人的连接不在这个进程上 —— 接着去别的实例的日志
   里找「收到跨实例定向投递」。
3. 那条也没有？看启动时那条日志：`跨实例转发已关闭` 的 WARNING，或者两个部署的频道名不一样。
4. 都正常但前端还是没反应？看「连接建立」里的`该用户连接数`，大于 1 说明多条连接都收到了，
   前端可能在按 `msg_id` 去重时把它当成重复丢了。

**消息内容一律不进日志**，只记字节数和顶层键名。上行消息体里可能有令牌或密码，而 operlog
那套按子串脱敏的机制在这条链路上不生效。

## 启停顺序

```python
# main.py 的 lifespan
await start_realtime(redis)  # 订阅 channel，起 listener
...
await close_realtime()  # 先停订阅，再关全部连接
await close_redis_client()  # 必须排在 close_realtime 之后
```

顺序反了的话：listener 会在一个已经关掉的 redis 连接上醒来；或者正在投递的消息撞上已经
关掉的连接。

## 已知缺口

- **地址只有 user_id 一维。** 一个用户为不同用途开两条连接时，每条都收到全部消息，靠前端
  按 `type` 自己过滤。真要在服务端按订阅过滤，该加的维度是"这条连接订阅什么"（topic），
  不是传输。
- **上行没有背压。** 客户端可以按 socket 的速度一直发，服务端逐条同步处理，没有排队和限流。
  真开放给外部客户端之前要加。
- **`disconnect_user` 目前没有生产调用方。** 强制下线实际靠第 7 步的定期复核发现会话没了
  然后关连接，跨实例天然生效，但最多晚一个 `auth_check_interval`（默认 60 秒）。要做"立即
  踢"得先有跨实例的踢人指令，现在的 `RealtimeDelivery` 表达不了。
- **`online_user_ids` / `connection_count` 只覆盖本进程。** 全站在线列表要各实例上报到 redis
  再汇总，那一层还没有。
- **握手 token 走 URL 查询参数**，可能进代理访问日志。后续可以换成短期一次性 ticket，注册表
  和 broker 一行不用改。
