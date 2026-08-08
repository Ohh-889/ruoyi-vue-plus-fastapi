"""实时推送的协议常量：消息类型、关闭码、默认频道。

关闭码取自 RFC 6455。WebSocket 直接把它写进关闭帧；SSE 没有关闭帧，改用一条 close 事件
把同一个码送到前端。两种传输因此共用一套语义，前端只需要一份处理逻辑。
"""

# ---- 消息类型 ----
#
# 信封里那个 type，前端按它做分支。命名统一是 `模块.资源.动作` 三级：模块多了之后两级一定
# 会撞名（谁都有 create），而撞名的表现是前端把两个模块的消息当成同一种处理。
#
# 下面三个是协议自己的，任何业务都会遇到，所以在基础设施这一层定。业务消息的类型由各模块
# 自己定，这里不留一张全局表 —— 那会变成谁都不敢删的文件，也把各模块的发版绑死。
#
# 连接就绪。认证通过、连接已进注册表，从这一刻起推送到得了。
CONNECTION_READY = "system.connection.ready"
# 服务端主动结束这条连接，data 带关闭码和原因。只有 SSE 用得上：WebSocket 有关闭帧。
CONNECTION_CLOSED = "system.connection.closed"
# 上行消息被拒。协议层面的拒绝（不是 JSON、没有 type、type 没人认领）和业务层面的拒绝
# （没有权限）都用它，具体哪一种看信封里的 code。
MESSAGE_ERROR = "system.message.error"

# 联调接口推的测试消息（app/api/v1/endpoints 下那两个 /push）。业务不要用它：那两个接口
# 只能给自己发，没有收件人授权这一步。
DEBUG_PUSHED = "system.debug.pushed"

# 回执类型的后缀。客户端发 `chat.message.send`，回执是 `chat.message.send.result`，
# 由 dispatcher 自动拼，业务侧不用各自声明一遍。
RESULT_SUFFIX = ".result"

# 投递指令的默认频道；可以通过 REALTIME_REDIS_CHANNEL 覆盖。
REALTIME_TOPIC = "global:websocket"

# RFC 6455 close codes。前端要按它决定"还连不连"，所以每个码的含义不能混用。
#
# 这次登录已经结束：认证失败、被登出、被封、Origin 不在白名单。前端必须停止重连。
POLICY_VIOLATION = 1008
# 客户端发了超过大小限制的消息，是客户端的 bug，重连也一样。
MESSAGE_TOO_BIG = 1009
# 服务端自己出问题了。退避之后可以重连。
INTERNAL_ERROR = 1011
# 服务端正在关闭（发版、重启）。退避之后重连，新实例会接住。
SERVICE_RESTART = 1012
# 出站队列积压，这条连接读得太慢被踢了。退避之后重连。
TRY_AGAIN_LATER = 1013

# 应用私有关闭码，RFC 6455 把 4000-4999 留给应用自己定义。
#
# 手里这张令牌不能用了，但这次登录还活着：过期了，或者被续签换成了新的。前端换新令牌重连
# 就行。和 1008 分开是因为 1008 意味着"这次登录已经结束"，前端拿到它必须停止重连；两种情况
# 混用一个码，前端要么该重连的时候不连，要么该跳登录页的时候死循环重连。
TOKEN_STALE = 4001
