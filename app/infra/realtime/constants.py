"""实时推送共用的关闭码与默认频道。

关闭码取自 RFC 6455。WebSocket 直接把它写进关闭帧；SSE 没有关闭帧，改用一条 close 事件
把同一个码送到前端。两种传输因此共用一套语义，前端只需要一份处理逻辑。
"""

# Redis Pub/Sub 默认频道；可以通过 REALTIME_REDIS_CHANNEL 覆盖。
REALTIME_TOPIC = "global:websocket"

# RFC 6455 close codes。
POLICY_VIOLATION = 1008
MESSAGE_TOO_BIG = 1009
INTERNAL_ERROR = 1011
SERVICE_RESTART = 1012
TRY_AGAIN_LATER = 1013

# 应用私有关闭码，RFC 6455 把 4000-4999 留给应用自己定义。
#
# 手里这张令牌不能用了，但这次登录还活着：过期了，或者被续签换成了新的。前端换新令牌重连
# 就行。和 1008 分开是因为 1008 意味着"这次登录已经结束"，前端拿到它必须停止重连；两种情况
# 混用一个码，前端要么该重连的时候不连，要么该跳登录页的时候死循环重连。
TOKEN_STALE = 4001
