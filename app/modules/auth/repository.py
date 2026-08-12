"""令牌和在线设备的存取。key 的拼法和过期时长只出现在这个文件里。

放 redis 不放进程内存：多节点部署时签发和校验多半落在不同节点上，而且重启不该把所有人
踢下线。过期交给 redis，不需要清理任务。

一次登录写六个 key：

    auth:token:<访问令牌摘要>       这张令牌背后的会话
    auth:refresh:<刷新令牌摘要>     配套的刷新记录
    auth:device:<sid>               这台设备当前拿着哪两张令牌
    auth:online:user:<租户>:<用户>  该用户所有 sid 的有序集合，score 是登录时间
    auth:online:tenant:<租户>       该租户所有 sid，给管理端的全站在线列表用
    auth:seen:<sid>                 最近活跃时间

中间三个是为多端准备的。踢人时由 sid 找到那两张令牌摘要直接删掉，所以**普通请求的开销
一点没变**：还是一次 GET，查不到就是 401。

两份索引各有各的用处，都要维护：按用户的那份撑起"我的在线设备"和设备上限，按租户的那份
撑起管理端的全站列表。合成一份不行——全站列表要么得扫 key（`KEYS auth:online:*` 会阻塞
redis），要么得先拿到全租户的用户 id。

`auth:seen:<sid>` 只在开了 `AUTH_TRACK_LAST_SEEN` 时才更新，是唯一一处会给请求增加开销的
地方。它单独一个 key，不进设备记录：那样每个请求都要把整条记录读出来再写回去，而且写回去
的瞬间可能正好把刚被踢掉的设备复活。

写入由 `last_seen.py` 的节流器按窗口挡一道，一台设备每个窗口最多写一次，不再随请求量涨。

它同时是闲置超时（`AUTH_IDLE_TIMEOUT_MINUTES`）的判定依据 —— 判定统一在这一层，读列表、
校验令牌、续签三条路各自都能碰到闲置会话，阈值散到用例里迟早配出两套规则。
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta

from app.infra.redis import PrefixedRedis
from app.infra.redis.decoding import as_str, as_str_list
from app.modules.auth.constants import KEY_NAMESPACE
from app.modules.auth.last_seen import LastSeenThrottle
from app.modules.auth.session import AuthSession, DeviceSession, OnlineDevice, RefreshRecord

# 签发一对令牌：六个 key 一起写，要么全写要么一个都不写。
#
# 焊成一段脚本而不是写六条命令，是为了续签那条路：续签期间用户可能正好在别处点了"下线
# 这台"，把设备 key 删掉。分开写的话，"设备还在吗"和"写新令牌"之间有一道缝，踢人落在缝
# 里就等于没踢——旧令牌确实没了，但续签又签出一对新的挂回去。
#
# KEYS: 设备、刷新令牌、访问令牌、用户索引、租户索引、活跃时间
# ARGV: 三个 JSON、TTL 秒数、登录时间（score）、sid、要不要求设备已存在、活跃时间初值
#
# 活跃时间用 SET 而不是 SETNX：续签也走这段脚本，它该把这台设备的活跃时间刷新成此刻。
#
# TTL 传 0 表示这个端配的是"永不过期"（`sys_client.timeout` 为 -1）。这时 SET 不带 EX，
# 顺带把 key 上可能残留的期限清掉——同一个 sid 上一次续签可能是在改配置之前签的。
#
# 两份索引是一个账号所有设备共用的，所以只延长、不缩短（`keep`）。各端时长不同之后，
# 一次一小时的登录会把整份索引的寿命拉到一小时，那些还能活七天的设备就跟着从在线列表里
# 消失了——设备 key 还在，人还登着，列表上却看不见也踢不掉。期限要在 ZADD 之前读：ZADD
# 建出来的新 key 本来就没有期限，读晚了和"配了永不过期"分不开。
_ISSUE_LUA = """
if ARGV[7] == '1' and redis.call('EXISTS', KEYS[1]) == 0 then
  return 0
end
local ttl = tonumber(ARGV[4])
local function put(key, value)
  if ttl > 0 then
    redis.call('SET', key, value, 'EX', ttl)
  else
    redis.call('SET', key, value)
  end
end
local function keep(key, prior)
  if ttl <= 0 then
    redis.call('PERSIST', key)
  elseif prior == -2 or (prior >= 0 and ttl > prior) then
    redis.call('EXPIRE', key, ttl)
  end
end
local user_ttl = redis.call('TTL', KEYS[4])
local tenant_ttl = redis.call('TTL', KEYS[5])
put(KEYS[1], ARGV[1])
put(KEYS[2], ARGV[2])
put(KEYS[3], ARGV[3])
redis.call('ZADD', KEYS[4], ARGV[5], ARGV[6])
keep(KEYS[4], user_ttl)
redis.call('ZADD', KEYS[5], ARGV[5], ARGV[6])
keep(KEYS[5], tenant_ttl)
put(KEYS[6], ARGV[8])
return 1
"""


class TokenRepository:
    def __init__(
        self,
        redis: PrefixedRedis,
        *,
        refresh_ttl: timedelta,
        access_ttl: timedelta,
        idle_timeout: timedelta | None = None,
        # 传 None 就是每个请求都写活跃时间。默认 None 而不是默认节流，是为了让直接构造
        # 仓储的测试拿到"每次都写"这个最容易断言的行为。
        last_seen_throttle: LastSeenThrottle | None = None,
    ) -> None:
        self._redis = redis
        self._refresh_ttl = refresh_ttl
        self._access_ttl = access_ttl
        self._idle_timeout = idle_timeout
        self._last_seen_throttle = last_seen_throttle

    @property
    def refresh_ttl(self) -> timedelta:
        """没有按端配时，刷新令牌能活多久。

        暴露出去而不是让用例自己也配一份，是为了让它只有一个值：两处各读一次配置的话，
        改了其中一处，响应里报的有效期就和 key 真正的过期时间对不上，而且不会有人发现。

        它现在是**兜底值**：这个端在 `sys_client.timeout` 上配了什么，由用例读出来按次传进
        `save` / `rotate`。走到这个兜底的只有两种情况——那一列配成了不限，或者会话是加这个
        字段之前签发的。
        """
        return self._refresh_ttl

    # --- 签发 ---------------------------------------------------------------

    async def save(
        self,
        *,
        sid: str,
        session: AuthSession,
        record: RefreshRecord,
        device: DeviceSession,
        ttl: timedelta | None,
    ) -> None:
        """登录：开一台新设备，写下这对令牌。

        `ttl` 是这条会话最长能活多久，由签发它的那个端决定（`sys_client.timeout`）。
        `None` 表示那个端配的是不限，此时六个 key 都不带期限——**它们不再自己回收**，只能
        靠登出、踢人和闲置超时清掉。

        必传，没有"不传就按全局算"这一档：`None` 已经占着"不限"的意思，再让它兼任"我没
        想好"，配漏了的调用方会拿到一批永不过期的 key，而且要等 redis 涨起来才发现。兜底
        值读 `refresh_ttl`，回落由调用方显式做。

        访问令牌的 key 按这个时长过期，不按它自己那个短得多的有效期。到期就消失的话，
        "令牌过期了"和"这张令牌根本没存在过"在读的时候完全一样，而前端要按这两种分岔：过期
        去续签（9999），不认识就跳登录页（8888）。所以真正的过期时间写在值里
        （`AuthSession.expires_at`），key 的 TTL 只负责兜底回收。
        """
        await self._issue(sid, session, record, device, require_device=False, ttl=ttl)

    async def rotate(
        self,
        *,
        sid: str,
        session: AuthSession,
        record: RefreshRecord,
        device: DeviceSession,
        ttl: timedelta | None,
    ) -> bool:
        """续签：把这台设备手里的令牌换成新的一对。设备已经被踢掉时一个 key 都不写，返回 False。

        少了这道判断，"秒踢"会被续签绕过去：被踢的那台手里还有一张没作废的刷新令牌，拿它
        换一对新的就复活了。

        `ttl` 同 `save`，续签沿用这台设备登录时定下的那一份。
        """
        return await self._issue(sid, session, record, device, require_device=True, ttl=ttl)

    async def _issue(
        self,
        sid: str,
        session: AuthSession,
        record: RefreshRecord,
        device: DeviceSession,
        *,
        require_device: bool,
        ttl: timedelta | None,
    ) -> bool:
        # 不限（None）在脚本里是 0，那边靠 <= 0 认。
        seconds = int(ttl.total_seconds()) if ttl is not None else 0
        written = await self._redis.eval(
            _ISSUE_LUA,
            6,
            self._device_key(sid),
            self._refresh_key(device.refresh_digest),
            self._access_key(device.access_digest),
            self._user_key(device.tenant_id, device.user_id),
            self._tenant_key(device.tenant_id),
            self._seen_key(sid),
            device.model_dump_json(),
            record.model_dump_json(),
            session.model_dump_json(),
            seconds,
            device.login_at.timestamp(),
            sid,
            "1" if require_device else "0",
            datetime.now(UTC).isoformat(),
        )
        return bool(written)

    # --- 校验 ---------------------------------------------------------------

    async def load(self, access_digest: str) -> AuthSession | None:
        """读访问令牌背后的会话，不存在返回 None。每个需要登录的请求都会走这里。"""
        return await self._redis.get_model(self._access_key(access_digest), AuthSession)

    async def take(self, access_digest: str) -> AuthSession | None:
        """取出访问令牌背后的会话并同时作废。登出用。"""
        raw = await self._redis.getdel(self._access_key(access_digest))
        return AuthSession.model_validate_json(raw) if raw is not None else None

    async def take_refresh(self, refresh_digest: str) -> RefreshRecord | None:
        """取出刷新令牌的记录并同时作废，不存在返回 None。

        用 GETDEL 一条命令做，一张刷新令牌因此只能用一次。写成 GET + DEL 两条时，两个并发
        的续签请求会双双在对方 DEL 之前读到记录，一张刷新令牌换出两对令牌。
        """
        raw = await self._redis.getdel(self._refresh_key(refresh_digest))
        return RefreshRecord.model_validate_json(raw) if raw is not None else None

    async def rotate_access(self, access_digest: str) -> None:
        """作废访问令牌，并留个墓碑说明它是被续签换掉的，不是登出作废的。

        不留墓碑的话两者都只是"查不到"，而它们对客户端意义相反：被换掉了，拿新令牌重连就行；
        被登出了，必须重新登录。墓碑只需要活到这张令牌本来的寿命为止——过了那个点，它就算
        还在也已经是过期令牌了。
        """
        await self._redis.delete(self._access_key(access_digest))
        await self._redis.set(self._rotated_key(access_digest), "1", ex=self._access_ttl)

    async def was_rotated(self, access_digest: str) -> bool:
        """这张访问令牌是不是被续签换掉的。只在 load 已经落空之后问，正常请求不会走到。"""
        return bool(await self._redis.exists(self._rotated_key(access_digest)))

    async def delete_refresh(self, refresh_digest: str) -> None:
        await self._redis.delete(self._refresh_key(refresh_digest))

    # --- 在线设备 -----------------------------------------------------------

    async def load_device(self, sid: str) -> DeviceSession | None:
        """读一台设备当前的状态，已经下线返回 None。续签时用它把描述信息带到新令牌上。"""
        return await self._redis.get_model(self._device_key(sid), DeviceSession)

    async def keep_alive(self, sid: str) -> bool:
        """记一次活跃，顺便回答这台设备还算不算在线。闲置超时的返回 False，并当场作废。

        开了 `AUTH_TRACK_LAST_SEEN` 时每个请求都会走这里。用 XX 只写已存在的 key，初值在
        签发令牌时一起写下。写不存在的 key 会给已经被踢掉的设备留下一条活跃记录，在线列表
        里就多出一台早就下线的设备。

        带 GET 一条命令拿到旧值再写新值：闲置判定要的正是"这次之前多久没动过"，分成 GET +
        SET 两条的话每个请求都要多跑一次往返。

        闲置阈值是全局的（`AUTH_IDLE_TIMEOUT_MINUTES`），不按端配：`sys_client` 上那两列配
        的是两张令牌各自的有效期，不是闲置超时，见 `Client.access_ttl` 的 docstring。
        """
        if self._last_seen_throttle is not None and not self._last_seen_throttle.should_write(sid):
            # 窗口内刚写过，这次连往返都不跑。跳过写也就跳过了闲置判定，而这是安全的：能落在
            # 窗口内说明这台设备几秒前才活跃过，判定必然通过。窗口必须小于闲置阈值，否则会出
            # 现"每次都刚好在窗口里"的会话再也判不到闲置，由 config.py 的校验器卡住。
            return True

        previous = as_str(
            await self._redis.set(
                self._seen_key(sid), datetime.now(UTC).isoformat(), xx=True, keepttl=True, get=True
            )
        )
        # 读不到旧值就是这台设备已经不在了（被踢掉或到期），判它闲置没有意义 —— 调用方手里
        # 那张令牌在校验时就过不去。列表那条路遇到同样的情况会退回登录时间，因为它看得到
        # 设备记录还在不在，这里看不到。
        if self._idle_timeout is None or previous is None:
            return True

        if datetime.now(UTC) - datetime.fromisoformat(previous) <= self._idle_timeout:
            return True

        await self._forget_sid(sid)
        return False

    async def list_devices(self, tenant_id: str, user_id: int) -> list[OnlineDevice]:
        """列出这个用户所有还在线的设备，最近登录的排在前面。"""
        return await self._read_index(self._user_key(tenant_id, user_id))

    async def list_tenant_devices(self, tenant_id: str) -> list[OnlineDevice]:
        """列出整个租户还在线的设备，最近登录的排在前面。管理端的在线用户列表用它。

        一次读全量再在内存里筛和分页，不按 ZSET 的下标分页：脏 sid 是在读到设备为空时才
        发现的，只读一页的话每页都可能少几条，总数也对不上。规模上限因此是"一个租户同时
        在线的会话数"，几千条没问题，十万级要改成另一套按状态落库的方案。

        RuoYi 的同一张列表是 `KEYS online_tokens:*` 加上逐个 GET —— KEYS 会阻塞 redis
        单线程，在线用户多了整个服务跟着卡。
        """
        return await self._read_index(self._tenant_key(tenant_id))

    def _is_idle(self, online: OnlineDevice) -> bool:
        """这台设备是不是已经闲置超时。没配 `AUTH_IDLE_TIMEOUT_MINUTES` 时永远不是。

        活跃时间的初值在签发令牌时就写下了，正常总读得到；万一没有（key 被人工删过），拿
        登录时间兜底 —— 判成"从登录起就没动过"，比当成永远活跃安全。
        """
        if self._idle_timeout is None:
            return False

        last_seen = online.last_seen or online.device.login_at
        return datetime.now(UTC) - last_seen > self._idle_timeout

    async def _read_index(self, index_key: str) -> list[OnlineDevice]:
        """按索引读出还活着的设备，顺手清掉脏 sid 和闲置超时的会话。

        脏 sid 的来源：设备 key 到点自己过期了，它的 sid 还留在有序集合里（成员不会跟着
        别的 key 过期）。读到空值就顺手摘掉，不需要清理任务。

        闲置超时的不是从列表里藏起来，是当场作废：它手里那两张令牌本来就不该还能用，只滤
        不删的话，列表说他下线了，他手里的刷新令牌却还能换出一对新的。
        """
        sids = as_str_list(await self._redis.zrevrange(index_key, 0, -1))
        if not sids:
            return []

        # 设备和活跃时间各一次 MGET，N 台设备两次往返，不做 N+1
        devices = [
            as_str(v) for v in await self._redis.mget([self._device_key(sid) for sid in sids])
        ]
        seens = [as_str(v) for v in await self._redis.mget([self._seen_key(sid) for sid in sids])]

        alive: list[OnlineDevice] = []
        stale: list[str] = []
        idle: list[OnlineDevice] = []
        for sid, raw, seen in zip(sids, devices, seens, strict=True):
            if raw is None:
                stale.append(sid)
                continue
            online = OnlineDevice(
                sid=sid,
                device=DeviceSession.model_validate_json(raw),
                last_seen=datetime.fromisoformat(seen) if seen else None,
            )
            (idle if self._is_idle(online) else alive).append(online)

        if stale:
            await self._redis.zrem(index_key, *stale)
        if idle:
            await self._forget(idle)
        return alive

    async def revoke(self, tenant_id: str, user_id: int, sid: str) -> bool:
        """下线一台设备：两张令牌连同设备记录一起删，并从两份在线索引里摘掉。

        设备记录说自己属于别人时当作查不到。sid 是从请求里来的，不查这一下，任何人都能拿
        别人的 sid 把别人踢下线——在线索引限定在调用方自己名下，但设备 key 是全局的。

        不留 `rotate_access` 那种墓碑：被踢的人应该跳登录页（8888）。留了墓碑他会拿到
        9999，前端跑去续签，而续签同样被拒，绕一圈才回到登录页。
        """
        device = await self._redis.get_model(self._device_key(sid), DeviceSession)
        if device is None or device.user_id != user_id or device.tenant_id != tenant_id:
            # 索引里可能还留着这个 sid（设备 key 已过期），一并摘掉
            await self._drop_from_indexes(tenant_id, user_id, [sid])
            return False

        await self._forget([OnlineDevice(sid, device, last_seen=None)])
        return True

    async def revoke_session(self, tenant_id: str, sid: str) -> bool:
        """管理端强退一台设备。它属于谁从设备记录里读，调用方只知道一个 sid。

        租户照样要核：sid 是从请求里来的，不核这一下，管理员拿到别的租户的 sid 就能踢人。
        设备记录已经不在时什么都不做，索引里可能留着的那个 sid 由下一次读列表顺手摘掉。
        """
        device = await self._redis.get_model(self._device_key(sid), DeviceSession)
        if device is None or device.tenant_id != tenant_id:
            return False

        await self._forget([OnlineDevice(sid, device, last_seen=None)])
        return True

    async def revoke_others(self, tenant_id: str, user_id: int, keep_sid: str) -> int:
        """下线这个用户除 keep_sid 之外的所有设备，返回下线了几台。

        改完密码、发现账号被别人用着的时候用它，保住手上这台，其余一次清干净。
        """
        victims = [
            online
            for online in await self.list_devices(tenant_id, user_id)
            if online.sid != keep_sid
        ]
        return await self._forget(victims)

    async def revoke_all(self, tenant_id: str, user_id: int) -> int:
        """下线这个账号的全部设备，返回下线了几台。停用账号、管理员强退走这一条。"""
        return await self._forget(await self.list_devices(tenant_id, user_id))

    async def _forget_sid(self, sid: str) -> bool:
        """按 sid 下线一台设备，不核对它属于谁。只给调用方已经确认过身份的路径用。"""
        device = await self._redis.get_model(self._device_key(sid), DeviceSession)
        if device is None:
            return False

        await self._forget([OnlineDevice(sid, device, last_seen=None)])
        return True

    async def _forget(self, devices: list[OnlineDevice]) -> int:
        """把这几台设备的痕迹全部删掉。一次往返，删到一半失败会留下能用的令牌。

        索引按每台设备自己记着的租户和用户摘：租户索引上的一批设备属于不同账号，拿其中
        一个人的 user_id 去 zrem 只摘得掉他那几台，剩下的会留在按用户的那份索引里。
        """
        if not devices:
            return 0

        owners: dict[tuple[str, int], list[str]] = defaultdict(list)
        async with self._redis.pipeline() as pipe:
            for online in devices:
                if self._last_seen_throttle is not None:
                    self._last_seen_throttle.forget(online.sid)
                pipe.delete(
                    self._access_key(online.device.access_digest),
                    self._refresh_key(online.device.refresh_digest),
                    self._device_key(online.sid),
                    self._seen_key(online.sid),
                )
                owners[(online.device.tenant_id, online.device.user_id)].append(online.sid)
            for (tenant_id, user_id), sids in owners.items():
                pipe.zrem(self._user_key(tenant_id, user_id), *sids)
                pipe.zrem(self._tenant_key(tenant_id), *sids)
            await pipe.execute()
        return len(devices)

    async def _drop_from_indexes(self, tenant_id: str, user_id: int, sids: list[str]) -> None:
        """只把 sid 从两份索引里摘掉，不动别的 key。设备本身已经不在了才会走到这里。"""
        async with self._redis.pipeline() as pipe:
            pipe.zrem(self._user_key(tenant_id, user_id), *sids)
            pipe.zrem(self._tenant_key(tenant_id), *sids)
            await pipe.execute()

    # --- key ----------------------------------------------------------------

    def _access_key(self, token_digest: str) -> str:
        return f"{KEY_NAMESPACE}:token:{token_digest}"

    def _refresh_key(self, token_digest: str) -> str:
        return f"{KEY_NAMESPACE}:refresh:{token_digest}"

    def _rotated_key(self, token_digest: str) -> str:
        return f"{KEY_NAMESPACE}:rotated:{token_digest}"

    def _device_key(self, sid: str) -> str:
        return f"{KEY_NAMESPACE}:device:{sid}"

    def _user_key(self, tenant_id: str, user_id: int) -> str:
        return f"{KEY_NAMESPACE}:online:user:{tenant_id}:{user_id}"

    def _tenant_key(self, tenant_id: str) -> str:
        return f"{KEY_NAMESPACE}:online:tenant:{tenant_id}"

    def _seen_key(self, sid: str) -> str:
        return f"{KEY_NAMESPACE}:seen:{sid}"
