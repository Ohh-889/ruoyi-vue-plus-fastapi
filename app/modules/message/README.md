# message

客户端通过 WebSocket 上行请求"把这条消息投给某些人"时，判断准不准发，然后投递。

## 对外入口

- `MessageService.send()` / `.broadcast_to_tenant()`（`service.py`）—— 两个用例。
- `register_message_handlers()`（`dependencies.py`）—— 装配，由 `app/main.py` 在启动时调
  一次，把两条上行命令的处理器登记进 dispatcher。

本模块没有 HTTP 接口。联调用的推送接口在 `app/api/v1/endpoints/websocket.py` 和 `sse.py`，
那两个不经过本模块 —— 它们只给当前登录用户发给自己，没有收件人要授权。

## 一条上行消息走完全程

```
客户端  {"id":"c_1","type":"message.direct.send","data":{"recipients":[42],"body":{…}}}
  │
  ▼ app/infra/websocket/handler.py   解信封
  ▼ InboundDispatcher                按 type 找处理器
  │
  ▼ handlers.py  direct_send_handler
  │   ├─ 解 data（形状不对 → 400）
  │   ├─ 开 tenant_scope + operator_scope
  │   ├─ 调用例
  │   └─ 回执 message.direct.send.result，data 是 {"message_id": …}
  │
  ▼ service.py  MessageService.send
  │   ├─ 授权（不通过 → 403，处理器转成信封）
  │   └─ await self._publish(recipients, {"message_id", "sender_id", "body"})
  │
  ▼ dependencies.py  _publish_direct        ← 消息类型在这里绑
      └─ send_to_users(..., message_type="message.direct.created")
```

**用例里一个消息类型都没有。** 它只知道"投给这些人"，`message_type` 绑在装配处，换传输
或者改类型名不用动业务规则。业务规则也因此能脱离传输层单测
（`tests/modules/message/test_service.py` 里没有 registry、没有 redis）。

`sender_id` 由用例填，取的是握手时认证过的身份，不收客户端在 body 里给的 —— 那等于让人
随便冒充谁。

## 消息类型

都在 `constants.py`，命名是 `模块.资源.动作`。这是**跨仓库契约**，改一个字前后端一起发版。

| 方向 | type | data |
|---|---|---|
| 上行 | `message.direct.send` | `{"recipients": [42], "body": {…}}` |
| 上行 | `message.broadcast.send` | `{"body": {…}}` |
| 下行 | `message.direct.created` | `{"message_id", "sender_id", "body"}` |
| 下行 | `message.broadcast.created` | 同上 |

回执类型是上行类型加 `.result`，由传输层统一拼。

群发的范围**固定是发送者自己的租户**，不接受客户端指定 —— 那等于让人自己挑要广播给哪个
租户。所以 `message.broadcast.send` 的 data 里没有租户字段。

三种拒绝：

| 情况 | 回给客户端 |
|---|---|
| data 形状不对（缺字段、类型不对、收件人为空） | `400`，type 是 `system.message.error` |
| 收件人里有别人 | `403 没有权限发送给指定用户` |
| 非超管尝试群发 | `403 没有权限群发消息` |

## 业务规则在哪

两条，都在 `service.py`：

| 规则 | 在哪 | 内容 |
|---|---|---|
| 定向投递 | `_ensure_recipients_allowed` | 只放行"发给自己" |
| 群发 | `_ensure_broadcast_allowed` | 只放行超管 |

都是骨架的保守默认。收件人由客户端指定，不校验就意味着任何登录用户能给任意 user_id 推任意
内容，而那条消息在前端通知中心里和真的系统通知长得一样。接自己的业务时替换这两个方法，
不要在调用处补判断。

超管判定借的是 user 模块的 `UserAuthority.is_super_admin`（`app/modules/user/authority.py`），
它现在只认 `id == 1`，是角色模块落地前的过渡，这条规则会跟着角色模块一起改。

判定时才开数据库会话（`dependencies.py` 的 `_SuperAdminGate`），不通过 `Depends` 注入：
WebSocket 的依赖在**连接建立时**解析一次，注进来的会话会跟着连接活几个小时，几十条长连接
就能把连接池耗光。

## 已知缺口

- 定向投递只放行"发给自己"，等于上行链路目前只能自己发给自己的其他设备。真实场景（聊天、
  工单流转）要自己实现。
- 群发按超管放行，粒度很粗：表达不了"运维角色也能发公告"。
- **消息不落库。** `message_id` 是内存里生成的，没有任何地方能按它查回这条消息，也没有已读
  和未读。投递走 Redis Pub/Sub：只保证在线投递，不存离线消息、不重放。必达的消息要先落库，
  再用推送提醒前端刷新。
- 上行处理跑在接收循环里，`await` 期间这条连接不收新消息、也不做会话复核。规则里出现慢
  查询时要改成投队列。
