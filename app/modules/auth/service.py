"""登录会话的生命周期：登录、续签、登出，以及"这张令牌是谁"。

本模块自己不碰任何表。用户和租户各自的规则留在各自的模块里，这一层只决定"先验什么、
再验什么"。令牌是本模块自己的东西，存取在 repository.py。

自助注册不在这里，见 registration.py；在线列表和强退见 online/：三者和令牌生命周期的
交集都只有一点点，改动的理由各不一样。

登录日志（`sys_logininfor`）记在 `journal.py`。RuoYi 把 `recordLogininfor` 撒在五个策略和
注册服务里，一共八处，加一种登录方式就得记得再抄一遍；这里所有方式共用 `login` 里的那一个
try/except，策略只管认人。
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.useragent import parse as parse_user_agent
from app.infra.ipregion import get_ip_region
from app.modules.auth.constants import GrantType
from app.modules.auth.credentials import LoginCredentials
from app.modules.auth.exceptions import (
    AccessTokenExpired,
    AccessTokenRotated,
    ClientIdMismatch,
    DeviceKicked,
    InvalidRefreshToken,
    NotAuthenticated,
    SessionIdle,
)
from app.modules.auth.journal import (
    LOGIN_SUCCESS_MESSAGE,
    LOGOUT_MESSAGE,
    UNKNOWN_CALLER,
    Caller,
    LoginJournal,
    failure_message,
)
from app.modules.auth.repository import TokenRepository
from app.modules.auth.session import (
    AuthSession,
    DeviceSession,
    IssuedTokens,
    OnlineDevice,
    RefreshRecord,
    SessionPolicy,
    digest,
    from_seconds,
    new_sid,
    new_token,
    to_seconds,
)
from app.modules.auth.strategies import LoginStrategy
from app.modules.client.service import AuthorizedClient, ClientService
from app.modules.logininfor.constants import LoginStatus
from app.modules.permission.service import PermissionService
from app.modules.tenant.service import TenantService
from app.modules.user.service import AuthenticatedUser, UserService

# 登录响应里"永不过期"报什么。跟着 `sys_client` 那两列和 sa-token 的约定走，都是 -1。
# 不报 0：客户端拿 0 去算下一次续签的时刻，算出来就是现在。
_NEVER_EXPIRES = -1


def _logged_in_before(one: OnlineDevice, other: OnlineDevice) -> bool:
    """one 那次登录是不是比 other 早。

    同一刻的两次登录靠 sid 分出先后，否则它们会互相放过对方，设备数会比上限多出一台。
    """
    return (one.device.login_at, one.sid) < (other.device.login_at, other.sid)


def _policy_of(record: AuthSession | RefreshRecord, fallback: SessionPolicy) -> SessionPolicy:
    """这条会话的两个时长，取自记录本身。

    `fallback` 是全局配置，只有加这两个字段之前签发的老记录才会用到。不能就地补 `None`——
    `None` 在这里的意思是"配的就是不限"，补错了写出来的是一批永不过期的 key。
    """
    return SessionPolicy(
        idle_timeout=from_seconds(record.idle_timeout_seconds, fallback.idle_timeout),
        session_ttl=from_seconds(record.session_ttl_seconds, fallback.session_ttl),
    )


def _client_of(
    record: AuthSession | RefreshRecord, policy: SessionPolicy
) -> AuthorizedClient | None:
    """把会话里存的那三列还原成客户端。加这几个字段之前签发的老会话拿到 None。

    时长由调用方把 `_policy_of` 的结果传进来。它和身份三列的可空性不一样——记录里没有
    client_id 只是不知道这次从哪个端来的，时长该按全局配置算这件事照样成立——所以分成两个
    函数，不让"没有客户端"顺带把时长也变成未知。
    """
    if record.client_id is None:
        return None
    return AuthorizedClient(
        client_id=record.client_id,
        client_key=record.client_key,
        device_type=record.device_type,
        idle_timeout=policy.idle_timeout,
        session_ttl=policy.session_ttl,
    )


class AuthService:
    def __init__(
        self,
        users: UserService,
        tenants: TenantService,
        clients: ClientService,
        journal: LoginJournal,
        tokens: TokenRepository,
        # 值写成 LoginStrategy[Any]：注册表是按运行时的 tag 取实现的，每个实现只认自己那
        # 一种凭据，"取出来的正好配得上这次的凭据"静态类型表达不了。保证它的是凭据类和
        # 策略在注册表里成对出现，由 test_strategies.py 盯着。
        strategies: Mapping[GrantType, LoginStrategy[Any]],
        permissions: PermissionService,
        *,
        access_ttl: timedelta,
        max_devices: int = 0,
        exclusive_device_type: bool = False,
        track_last_seen: bool = True,
    ) -> None:
        self._users = users
        self._tenants = tenants
        self._clients = clients
        self._journal = journal
        self._tokens = tokens
        self._strategies = strategies
        self._permissions = permissions
        self._access_ttl = access_ttl
        self._max_devices = max_devices
        self._exclusive_device_type = exclusive_device_type
        self._track_last_seen = track_last_seen

    async def login(
        self, credentials: LoginCredentials, *, caller: Caller = UNKNOWN_CALLER
    ) -> IssuedTokens:
        """登录，成功后签发一对令牌。

        校验顺序：客户端 → 租户 → 这种方式自己的凭据。客户端在最前面：一个没登记或者被停掉
        的端，不该拿登录接口去试租户和账号存不存在；凭据放最后，前面任何一步失败都不该泄漏
        "这个账号存不存在"。

        认人那一步交给 `strategies`，各方式验什么、按什么顺序验，在它们自己的类里。这里往下
        （记登录、发令牌）所有方式完全一样，所以不进策略。

        成功和失败都要记进登录日志。失败那条尤其重要——它是"有人在试这个账号"的唯一证据。
        """
        client: AuthorizedClient | None = None
        try:
            client = await self._clients.ensure_grant_allowed(
                credentials.client_id, credentials.grant_type
            )
            await self._tenants.ensure_usable(credentials.tenant_id)

            # 取得出来是凭据类型保证的：一种凭据只对应一种 grant_type，而每种 grant_type
            # 在注册表里都有实现，由 test_strategies.py 盯着。
            user = await self._strategies[credentials.grant_type].identify(credentials)
        except Exception as exc:
            # 只记一笔就原样上抛，异常该怎么变成 HTTP 还是异常处理器的事。这里捕获 Exception
            # 而不是某个基类：任何一种失败都值得记，包括我们没预料到的那种。
            await self._journal.record(
                tenant_id=credentials.tenant_id,
                username=credentials.identity,
                status=LoginStatus.FAIL,
                message=failure_message(exc),
                caller=caller,
                client=client,
            )
            raise

        # 先记登录信息再发令牌。反过来的话，这一步失败会让接口返回 500，而令牌已经写进
        # redis 了，前端没收到也就不会用，那条会话要挂到过期才消失。
        await self._users.record_login(user.id, caller.ip)
        # 记的是库里那个账号名，不是用户填的东西：邮箱登录填的是邮箱，两条日志要能对到同一个人
        await self._journal.record(
            tenant_id=user.tenant_id,
            username=user.username,
            status=LoginStatus.SUCCESS,
            message=LOGIN_SUCCESS_MESSAGE,
            caller=caller,
            client=client,
        )

        # 先签发再挤设备，顺序不能反：刚登录的这台是最新的一台，它必须留下，被挤掉的是别人。
        sid = new_sid()
        tokens = await self._issue(
            user,
            client,
            sid=sid,
            # 这次登录的端说了算：`sys_client` 的 active_timeout / timeout。
            policy=SessionPolicy(idle_timeout=client.idle_timeout, session_ttl=client.session_ttl),
            caller=caller,
        )
        await self._make_room(user.tenant_id, user.id, keep_sid=sid, client=client)
        return tokens

    async def refresh(self, refresh_token: str) -> IssuedTokens:
        """拿刷新令牌换一对新的。

        旧的两张当场作废，所以一张刷新令牌只能用一次；被偷走的那张一旦被真正的用户先用掉，
        攻击者手上那张就失效了。

        这里会重新查库，账号被停用、被删、租户过期都在这一步生效：访问令牌的有效期因此
        也是"封号之后最长还能用多久"的上限。

        换发的令牌仍然挂在原来那个 sid 下：同一台设备一路轮换，不新开一次登录。设备已经被
        下线时这里签不出来，见 `_issue`。

        取出刷新令牌之后任何一步失败，这条会话整条作废，见下面那段 except。
        """
        record = await self._tokens.take_refresh(digest(refresh_token))
        if record is None:
            raise InvalidRefreshToken("刷新令牌不存在或已经用过")

        try:
            await self._tokens.rotate_access(record.access_digest)
            await self._tenants.ensure_usable(record.tenant_id)
            user = await self._users.get_active(record.user_id)

            # 设备记录要原样带进换发的令牌里：登录时间、IP、浏览器说的是"这次登录"，不能被
            # 每半小时一次的续签改写，否则在线列表里每台设备的登录时间都是刚刚。
            previous = await self._tokens.load_device(record.sid) if record.sid else None
            if record.sid and previous is None:
                raise DeviceKicked("这台设备已经被下线")

            # 闲置超时也要拦在这里，不能只拦在校验令牌那条路上：关掉页面放一夜再回来的人，
            # 手里的访问令牌早过期了，前端第一个动作就是拿刷新令牌来续签。放过这一次，闲置
            # 超时就形同虚设。判定必须在签发之前——续签本身会把活跃时间刷成此刻。
            #
            # 阈值从设备记录里读，那是这台设备登录时它那个端配的。`previous` 不为 None 就
            # 意味着 record.sid 有值——它只在有 sid 时才去加载。
            if previous is not None and not await self._tokens.keep_alive(
                record.sid,
                idle_timeout=from_seconds(previous.idle_timeout_seconds, self._tokens.idle_timeout),
            ):
                raise SessionIdle("会话闲置过久，已作废")

            # 加设备索引之前签发的刷新令牌没有 sid，给它开一台新设备。当成"已被下线"的话，
            # 升级上线的那一刻，所有还登着的人都会在下一次续签时被踢回登录页。
            sid = record.sid or new_sid()

            # 客户端不重查，原样带过去。这里没有 clientId 可校验，重查也只是拿同一行数据；
            # "续签时客户端被停用了还能不能续"是另一件事，见 README 的缺口。
            # 时长沿用登录时定下的那一份，不回头查 sys_client：改那两列只对之后的新登录
            # 生效，已经在线的会话不会中途换一套时长（sa-token 同理）。
            policy = _policy_of(record, self._configured_policy)
            return await self._issue(
                user,
                _client_of(record, policy),
                sid=sid,
                policy=policy,
                previous=previous,
            )
        except Exception:
            # 走到这里时两张令牌都已经作废了，设备记录和两份在线索引却还在，指着两个已经不
            # 存在的摘要挂到刷新令牌到期为止——列表里就多出一台点不动的设备。把这条会话收
            # 干净，账号被停用那种情况下也不会留下一条"还在线"的假记录。
            if record.sid:
                await self._tokens.revoke(record.tenant_id, record.user_id, record.sid)
            raise

    async def logout(self, token: str | None, *, caller: Caller = UNKNOWN_CALLER) -> None:
        """登出，把这次登录的两张令牌一起删掉。

        令牌已经失效时不报错。报错的话，"点登出 → 网络超时 → 再点一次"会弹一个红框，
        而这次登出其实是成功的。同理，那种情况下也不记日志：会话都查不到了，记不出是谁。

        没带令牌（None）同样当成功：登出要的结果就是这张令牌不能再用，而没带的时候这个
        结果本来就成立。回 401 的话，令牌过期后点退出会拿到一个 8888，前端接着又跳一次
        登出流程。
        """
        if token is None:
            return

        session = await self._tokens.take(digest(token))
        if session is None:
            return

        await self._tokens.delete_refresh(session.refresh_digest)
        # 设备记录连同在线索引一起清掉，否则登出之后这台还挂在"我的在线设备"里，用户会以为
        # 没登出成功。访问令牌已经被上面那句 take 删了，这里只剩收尾。
        await self._tokens.revoke(session.tenant_id, session.user_id, session.sid)
        await self._journal.record(
            tenant_id=session.tenant_id,
            username=session.username,
            # 登出是成功完成的动作。这张表的 status 只有成功/失败两个值，分不出它和登录，
            # 靠 msg 区分——跟着 RuoYi 的表结构走。
            status=LoginStatus.SUCCESS,
            message=LOGOUT_MESSAGE,
            caller=caller,
            # 登录时存进会话的那个端。不存的话这里只能留空——登出请求里没有 clientId，
            # 而且这时候已经没有任何东西能指回那一行了。
            client=_client_of(session, _policy_of(session, self._configured_policy)),
        )

    async def resolve(self, token: str) -> AuthSession:
        """校验访问令牌，返回它背后的登录会话。每个需要登录的接口都会走这里。

        "不认识"和"过期了"分成两个异常，因为前端要按这两种走完全不同的路：一个跳登录页，
        一个自动续签后重放。会话记录之所以能撑到过期之后还查得到，见 repository.save。

        查不到时会多问一次"是不是被续签换掉的"。只有失败路径付这次开销，正常请求一次读到底。
        """
        access_digest = digest(token)
        session = await self._tokens.load(access_digest)
        if session is None:
            if await self._tokens.was_rotated(access_digest):
                raise AccessTokenRotated("访问令牌已经被续签换掉")
            raise NotAuthenticated("访问令牌不存在或已失效")
        if session.is_expired(datetime.now(UTC)):
            raise AccessTokenExpired("访问令牌已过期")

        # 整套会话机制里唯一按请求量花钱的一步，所以给了开关。放在校验通过之后：拿着废令牌
        # 来的请求不该把任何东西写进 redis。闲置超时也在这一步判——判定要的"上次什么时候来
        # 过"正是这次要覆盖掉的值，分开读会多跑一次往返。
        #
        # 这条会话有闲置超时的话，即使关掉 `AUTH_TRACK_LAST_SEEN` 也照写不误：活跃时间是
        # 判定的唯一依据，不写等于 `sys_client.active_timeout` 配了个永远不生效的值，而且
        # 不看在线列表根本发现不了。全局那一份靠 `Settings` 的 validator 在启动时挡住同样
        # 的配错，按端配的挡不住——值在库里，起服务的时候还没人读它。
        idle_timeout = _policy_of(session, self._configured_policy).idle_timeout
        if session.sid and (self._track_last_seen or idle_timeout is not None):
            if not await self._tokens.keep_alive(session.sid, idle_timeout=idle_timeout):
                raise SessionIdle("会话闲置过久，已作废")
        return session

    async def resolve_for_connection(
        self, token: str, *, client_id: str | None, require_client_id: bool
    ) -> AuthSession:
        """长连接握手用：验令牌，再确认连过来的是当初签发它的那个端。

        比 resolve 多这一道，是因为长连接只在握手时核一次凭据，之后几个小时都不再核。
        握手的 token 还常常走查询参数，会留在代理访问日志里；绑上 client_id，捡到令牌的人
        还得再猜对一个值才连得上。
        """
        session = await self.resolve(token)
        if require_client_id and (client_id is None or session.client_id != client_id):
            raise ClientIdMismatch("clientId 与签发令牌的端不一致")
        return session

    # --- 多端登录 -----------------------------------------------------------

    async def _make_room(
        self, tenant_id: str, user_id: int, *, keep_sid: str, client: AuthorizedClient | None
    ) -> None:
        """新登录之后，把该让位的设备挤下线。两条规则各自可以单独开关。

        都在签发之后跑，所以刚登录的这台已经在列表里。只查一次在线列表，两条规则共用。

        **只挤比自己旧的那些。** 同一个账号两次登录几乎同时完成时，两边各自读到的列表里都
        有对方，光凭"不是我自己"来筛，同端互斥会让两台互相挤掉，两个人都是刚登录就掉线。
        按登录时间比，最新的那次登录一定留得下来。
        """
        if self._max_devices <= 0 and not self._exclusive_device_type:
            return

        devices = await self._tokens.list_devices(tenant_id, user_id)
        mine = next((online for online in devices if online.sid == keep_sid), None)
        if mine is None:
            # 这台已经被更新的一次登录挤掉了，那就轮不到它挤别人
            return

        victims: dict[str, OnlineDevice] = {}

        # 同端互斥：同一种设备类型上只留最新的那次登录，手机和电脑仍然并存。
        # device_type 为空时不判——那说明这次登录没带客户端，无从知道它算哪一类端。
        if self._exclusive_device_type and client is not None and client.device_type:
            victims |= {
                online.sid: online
                for online in devices
                if online.device.device_type == client.device_type
            }

        # 数量上限：list_devices 最近登录的在前，超编的就是尾巴上那几台。
        if self._max_devices > 0:
            victims |= {online.sid: online for online in devices[self._max_devices :]}

        for online in victims.values():
            if _logged_in_before(online, mine):
                await self._tokens.revoke(tenant_id, user_id, online.sid)

    # --- 签发 ---------------------------------------------------------------

    async def _issue(
        self,
        user: AuthenticatedUser,
        client: AuthorizedClient | None,
        *,
        sid: str,
        policy: SessionPolicy,
        caller: Caller = UNKNOWN_CALLER,
        previous: DeviceSession | None = None,
    ) -> IssuedTokens:
        """签发一对令牌，挂在 sid 这台设备下。登录和续签共用，两条路发出来的东西必须完全一样。

        客户端信息一路带进会话和刷新记录：登出要记进登录日志，在线设备列表也要显示它。

        传了 `previous` 就是在给一台已经在线的设备换发（续签），这时设备的描述信息沿用旧的，
        而且这台设备已经被下线的话一个 key 都不写。不传就是开一台新设备。

        `policy` 是这条会话的两个时长，由调用方取好传进来：登录取自这次的端，续签取自刷新
        记录里存着的那一份（`_policy_of`）。不在这里从 `client` 上读，是因为续签那条路的
        client 是从记录还原出来的，"这个端没记下来"和"这个端配了不限"在那儿长得一模一样，
        而两者签出来的 key 一个有期限、一个永远不过期。
        """
        access, refresh = new_token(), new_token()
        access_digest, refresh_digest = digest(access), digest(refresh)
        now = datetime.now(UTC)

        idle_timeout, session_ttl = policy.idle_timeout, policy.session_ttl
        # 访问令牌不能比整条会话还长命。一个端把 timeout 配得比访问令牌有效期还短时，装着
        # 会话的那个 key 会先于 `expires_at` 消失，而这两种情况前端走的是相反的两条路：
        # 过期去续签（9999），查不到就跳登录页（8888）。响应里的 expiresIn 同理——报一个
        # 会话活不到的数字，等于让客户端算着时间去续一张早就没了的令牌。
        access_ttl = self._access_ttl if session_ttl is None else min(self._access_ttl, session_ttl)

        # 授权在这里算，登录和续签都会经过：改完角色最迟到下一次续签生效，不用把人踢下线。
        authority = await self._permissions.authority_of(user.id)

        session = AuthSession(
            user_id=user.id,
            tenant_id=user.tenant_id,
            username=user.username,
            nickname=user.nickname,
            sid=sid,
            dept_name=user.dept_name,
            dept_id=user.dept_id,
            client_id=client.client_id if client else None,
            client_key=client.client_key if client else None,
            device_type=client.device_type if client else None,
            idle_timeout_seconds=to_seconds(idle_timeout),
            session_ttl_seconds=to_seconds(session_ttl),
            issued_at=now,
            expires_at=now + access_ttl,
            refresh_digest=refresh_digest,
            permissions=authority.permissions,
            roles=authority.roles,
        )
        record = RefreshRecord(
            user_id=user.id,
            tenant_id=user.tenant_id,
            sid=sid,
            client_id=client.client_id if client else None,
            client_key=client.client_key if client else None,
            device_type=client.device_type if client else None,
            idle_timeout_seconds=to_seconds(idle_timeout),
            session_ttl_seconds=to_seconds(session_ttl),
            access_digest=access_digest,
        )
        browser, os_name = parse_user_agent(caller.user_agent)
        device = DeviceSession(
            user_id=user.id,
            tenant_id=user.tenant_id,
            username=user.username,
            access_digest=access_digest,
            refresh_digest=refresh_digest,
            client_id=client.client_id if client else None,
            client_key=client.client_key if client else None,
            device_type=client.device_type if client else None,
            idle_timeout_seconds=to_seconds(idle_timeout),
            session_ttl_seconds=to_seconds(session_ttl),
            ip=previous.ip if previous else caller.ip,
            # 归属地在登录时解析一次。每次展示都现查的话，一张十行的列表就是十次地址库查询，
            # 而这个值在一台设备的一生里不会变。查不出来也不会抛，见 IpRegion.locate。
            location=previous.location if previous else get_ip_region().locate(caller.ip),
            browser=previous.browser if previous else browser,
            os=previous.os if previous else os_name,
            login_at=previous.login_at if previous else now,
        )

        if previous is None:
            await self._tokens.save(
                sid=sid, session=session, record=record, device=device, ttl=session_ttl
            )
        elif not await self._tokens.rotate(
            sid=sid, session=session, record=record, device=device, ttl=session_ttl
        ):
            # 上面读设备到这里写令牌之间还有一道缝，用户正好在这段时间点了"下线这台"就落在
            # 缝里。仓储那边靠一段脚本把"设备还在吗"和"写令牌"焊成一步，缝里的踢人不会白踢。
            raise DeviceKicked("这台设备已经被下线")

        return IssuedTokens(
            access_token=access,
            refresh_token=refresh,
            expires_in=int(access_ttl.total_seconds()),
            refresh_expires_in=(
                int(session_ttl.total_seconds()) if session_ttl is not None else _NEVER_EXPIRES
            ),
        )

    @property
    def _configured_policy(self) -> SessionPolicy:
        """没有按端配时的两个时长，来自全局配置。

        读的是仓储上那两个值，本类不再自己读一遍配置：两处各配一份的话，改了其中一处，
        响应里报的有效期就和 key 真正的过期时间对不上，而且不会有人发现。
        """
        return SessionPolicy(
            idle_timeout=self._tokens.idle_timeout, session_ttl=self._tokens.refresh_ttl
        )
