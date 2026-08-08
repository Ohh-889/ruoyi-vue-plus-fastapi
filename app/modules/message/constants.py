"""本模块在实时协议上占的消息类型。

命名是 `模块.资源.动作`，和别的模块靠第一级隔开。这几个是**跨仓库契约**：前端按它们分支，
改一个字前后端要一起发版。

回执类型不在这里声明：dispatcher 统一给命令类型加 ".result"，见
`app.infra.realtime.constants.RESULT_SUFFIX`。
"""

# ---- 上行：客户端要服务端做什么 ----
# 把消息投给指定的人。data 形状 {"recipients": [42], "body": {...}}
DIRECT_SEND = "message.direct.send"
# 把消息发给本租户所有在线的人。data 形状 {"body": {...}}，范围不接受客户端指定。
BROADCAST_SEND = "message.broadcast.send"

# ---- 下行：服务端告诉客户端发生了什么 ----
# 有人给你发了一条定向消息。
DIRECT_CREATED = "message.direct.created"
# 有一条群发消息。和上面分开，前端可以把它渲染成公告而不是私信。
BROADCAST_CREATED = "message.broadcast.created"
