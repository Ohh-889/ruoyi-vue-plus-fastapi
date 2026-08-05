"""每个 redis 命令的 key 长在第几个参数上。

单独成文件，是因为这张表的改动理由和客户端行为无关：用到了没登记的命令就来这里补一条，
不需要看懂 `client.py` 里的参数改写逻辑，也不该顺手改到它。

未登记的命令一律抛 UnmappedCommandError，不原样放行。放行会把 key 静默写到没有前缀的
地方，等发现时数据已经脏了。报错很吵，但错在开发期，不会带到线上。

pub/sub 的频道名走同一张表。频道和 keyspace 是两套命名空间，但共用一个 redis 的两套部署
必须互相收不到对方的消息，所以它也得带前缀。
"""

from __future__ import annotations

# (start, stop, step)：对 execute_command 的 args 做切片，取出 key 所在的位置。
# args[0] 是命令名，所以下标从 1 开始；stop=None 表示一直到末尾。
KeySpec = tuple[int, int | None, int]

_ONE: KeySpec = (1, 2, 1)  # args[1]，单 key
_ALL: KeySpec = (1, None, 1)  # args[1:]，变长 key 列表
_PAIRS: KeySpec = (1, None, 2)  # args[1::2]，key value 交替
_TWO: KeySpec = (1, 3, 1)  # args[1:3]，源 key + 目标 key

_SINGLE_KEY_COMMANDS = """
    GET SET SETNX SETEX PSETEX GETSET GETDEL GETEX APPEND STRLEN
    INCR INCRBY INCRBYFLOAT DECR DECRBY
    EXPIRE PEXPIRE EXPIREAT PEXPIREAT TTL PTTL PERSIST TYPE DUMP
    SETRANGE GETRANGE SETBIT GETBIT BITCOUNT
    HGET HSET HSETNX HDEL HGETALL HKEYS HVALS HLEN HEXISTS HINCRBY HINCRBYFLOAT
    HMGET HMSET HRANDFIELD HSCAN
    SADD SREM SMEMBERS SISMEMBER SMISMEMBER SCARD SPOP SRANDMEMBER SSCAN
    ZADD ZREM ZSCORE ZMSCORE ZINCRBY ZCARD ZCOUNT ZRANGE ZREVRANGE ZRANGEBYSCORE
    ZREVRANGEBYSCORE ZRANK ZREVRANK ZPOPMIN ZPOPMAX ZREMRANGEBYRANK
    ZREMRANGEBYSCORE ZSCAN
    LPUSH LPUSHX RPUSH RPUSHX LPOP RPOP LLEN LRANGE LREM LSET LINDEX LTRIM LINSERT
    XADD XLEN XRANGE XREVRANGE XDEL XTRIM
    PFADD
"""
# 刻意没登记的：RANDOMKEY（返回值是 key，需要 unmap）、XREAD/XREADGROUP（key 在 STREAMS
# 之后，位置不固定）、ZUNIONSTORE/GEORADIUS 一类（key 数量由参数决定）。用到时会抛错，
# 那时再按它真实的 key 位置补进来。

_MULTI_KEY_COMMANDS = """
    DEL UNLINK EXISTS MGET TOUCH WATCH
    SINTER SUNION SDIFF SINTERCARD PFCOUNT
"""

# pub/sub：频道名（PSUBSCRIBE 是频道模式）从 args[1] 起变长排列。
# 不带参数的 UNSUBSCRIBE / PUNSUBSCRIBE 表示退订全部，切片为空，天然不受影响。
_CHANNEL_COMMANDS = """
    SUBSCRIBE UNSUBSCRIBE PSUBSCRIBE PUNSUBSCRIBE
"""
# 没登记 SSUBSCRIBE / SPUBLISH：那是 redis 集群的分片 pub/sub，本项目还没用到。

# 不带 key 的命令：连接握手（AUTH/HELLO/SELECT）走的是 connection.send_command，
# 不经过这里，所以不必登记；这里只列业务代码会直接调到的。
_NO_KEY_COMMANDS = """
    PING ECHO INFO DBSIZE TIME LASTSAVE
    FLUSHDB FLUSHALL
    MULTI EXEC DISCARD UNWATCH
"""

# 多词命令，redis-py 会把 "SCRIPT LOAD" 这样整串作为 args[0] 传进来。
_NO_KEY_MULTIWORD = [
    "SCRIPT LOAD",
    "SCRIPT EXISTS",
    "SCRIPT FLUSH",
    "CLIENT SETINFO",
    "CLIENT GETNAME",
    "CLIENT SETNAME",
    "CLIENT ID",
    "CONFIG GET",
    "CONFIG SET",
    "COMMAND DOCS",
    "MEMORY USAGE",
]

KEY_SPEC: dict[str, KeySpec | None] = {
    **dict.fromkeys(_SINGLE_KEY_COMMANDS.split(), _ONE),
    **dict.fromkeys(_MULTI_KEY_COMMANDS.split(), _ALL),
    **dict.fromkeys(_CHANNEL_COMMANDS.split(), _ALL),
    "PUBLISH": _ONE,
    **dict.fromkeys(("MSET", "MSETNX"), _PAIRS),
    **dict.fromkeys(("RENAME", "RENAMENX", "SMOVE", "COPY", "LMOVE", "RPOPLPUSH"), _TWO),
    **dict.fromkeys(_NO_KEY_COMMANDS.split(), None),
    **dict.fromkeys(_NO_KEY_MULTIWORD, None),
}

# 下面三组是 KEY_SPEC 的切片规则表达不了的命令，key 位置要单独算，规则见 client.py。
# 返回值里带 key、需要 unmap 的命令。
SCAN_COMMANDS = frozenset({"SCAN", "KEYS"})
# KEYS[] 由调用方显式传入，位置由 numkeys 决定。
SCRIPT_COMMANDS = frozenset({"EVAL", "EVALSHA", "EVAL_RO", "EVALSHA_RO", "FCALL", "FCALL_RO"})
# SCAN 的 pattern 跟在 MATCH 后面，bytes / str 两种写法都可能出现。
MATCH_TOKENS = (b"MATCH", "MATCH")


class UnmappedCommandError(NotImplementedError):
    """命令未在 KEY_SPEC 中登记 key 位置。"""

    def __init__(self, command: str) -> None:
        super().__init__(
            f"redis 命令 {command!r} 未在 KEY_SPEC 中登记 key 位置。"
            f"请在 app/infra/redis/keyspec.py 补上它的 KeySpec。放行会导致 key 被静默写到"
            f"没有前缀的地方。"
        )
