"""装配：把 auth 用到的几个模块的用例入口接上，并把配置读成参数。

依赖的是别的模块的 service，不是它们的 repository 或模型。测试里换实现走这里：

    app.dependency_overrides[get_auth_service] = lambda: FakeAuthService()

`CurrentUserDep` 是本模块给外部模块的第二个入口（另一个是 `service.py`）。别的模块要
"当前登录的是谁"就声明它，不要自己去解 Authorization 头：那样令牌格式一改，散在各处的
解析代码要一个个跟着改，漏掉一个就是一条不校验的路。

`require_perm` / `require_role` 也在这里，和它同一条理由：它们读的就是这个会话。授权怎么
算出来的在 permission 模块，那边**不能**反过来 import 本文件——签发令牌时要用它算授权，
两头互相 import 会成环。

放模块根上而不是 `api/deps.py`：十六个模块的路由都要挂 `SuperAdminDep` / `CurrentUserDep` /
`require_perm`，menu 的 `api/deps.py` 还要拿 `CurrentUserDep` 组它自己的调用者。跨模块
import 对方的 `api/` 是不允许的，CI 会拦。本文件又没有任何只有 api 层用得着的东西——没有
labels、没有 schemas——所以整个搬下来，`api/deps.py` 不再存在。

上半部分是 provider 函数，`XxxDep` 别名集中在文件末尾。
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from typing import Annotated, Any
from urllib.parse import urlsplit

import structlog
from fastapi import Depends, Request, params
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.api.deps import RedisDep
from app.config import get_settings
from app.core.clientip import client_ip
from app.core.data_scope import set_current_data_scope
from app.core.sensitive import SensitiveGuard, set_guard
from app.core.tenant import require_current_tenant_id, set_current_tenant_id
from app.infra.db.identity import Operator, set_current_operator
from app.modules.auth.constants import GrantType
from app.modules.auth.exceptions import AuthError, NotAuthenticated
from app.modules.auth.journal import Caller, LoginJournal
from app.modules.auth.last_seen import get_last_seen_throttle
from app.modules.auth.lockout import LoginLockout
from app.modules.auth.online import OnlineService
from app.modules.auth.registration import RegistrationService
from app.modules.auth.repository import TokenRepository
from app.modules.auth.service import AuthService
from app.modules.auth.session import AuthSession
from app.modules.auth.strategies import EmailLogin, LoginStrategy, PasswordLogin, SmsLogin
from app.modules.captcha.dependencies import CaptchaServiceDep
from app.modules.client.dependencies import ClientServiceDep
from app.modules.config.dependencies import ConfigServiceDep
from app.modules.emailcode.dependencies import EmailCodeServiceDep
from app.modules.logininfor.dependencies import LoginInfoServiceDep
from app.modules.permission.data_scope import DataScopeService
from app.modules.permission.dependencies import DataScopeServiceDep, PermissionServiceDep
from app.modules.permission.exceptions import PermissionDenied
from app.modules.permission.matcher import Mode, satisfies
from app.modules.role.constants import SUPER_ADMIN_ROLE_KEY, TENANT_ADMIN_ROLE_KEY
from app.modules.smscode.dependencies import SmsCodeServiceDep
from app.modules.tenant.dependencies import DynamicTenantServiceDep, TenantServiceDep
from app.modules.tenant.service import DynamicTenantService
from app.modules.user.dependencies import UserServiceDep

# auto_error=False 是为了自己抛 NotAuthenticated。HTTPBearer 默认抛的 HTTPException 走通用
# 处理器，业务码是 "401"，而前端要看到 8888 才会跳登录页。
_bearer = HTTPBearer(auto_error=False, description="登录接口返回的 token")

logger = structlog.get_logger(__name__)


def get_caller(request: Request) -> Caller:
    """这次请求是从哪儿来的，给登录日志用。

    IP 走 core 那个取法，X-Forwarded-For 只有开了 TRUST_PROXY 才认：一个能被伪造的 IP
    比没有 IP 更糟。
    """
    return Caller(ip=client_ip(request), user_agent=request.headers.get("user-agent"))


def get_request_host(request: Request) -> str | None:
    """这次请求打在哪个域名上。登录页据此挑出该显示哪几家租户。

    先看 Referer 再退回请求自己的 Host：本地开发时前端跑在 dev server 上，请求转发过来的
    Host 是 localhost，只有 Referer 里留着 hosts 文件配的那个虚拟域名。

    端口一律去掉。`sys_tenant.domain` 存的是域名，Referer 里带着 `:5173` 的话一家都匹配不上。
    """
    referer = request.headers.get("referer")
    if referer:
        host = urlsplit(referer).hostname
        if host:
            return host
    return request.url.hostname


def get_token_repository(redis: RedisDep) -> TokenRepository:
    settings = get_settings()
    return TokenRepository(
        redis,
        refresh_ttl=timedelta(days=settings.auth_refresh_token_expire_days),
        access_ttl=timedelta(minutes=settings.auth_access_token_expire_minutes),
        # 0 表示不判闲置，传 None 而不是 timedelta(0)：后者会把每条会话都判成刚一有动静
        # 就超时。
        idle_timeout=(
            timedelta(minutes=settings.auth_idle_timeout_minutes)
            if settings.auth_idle_timeout_minutes > 0
            else None
        ),
        # 节流器是进程级的，不能跟着仓储每个请求新建一个——那样它记下的东西活不过这次请求，
        # 每个请求还是照写。
        last_seen_throttle=get_last_seen_throttle(),
    )


def get_login_lockout(redis: RedisDep) -> LoginLockout:
    settings = get_settings()
    return LoginLockout(
        redis,
        max_attempts=settings.auth_max_retry_count,
        lock_ttl=timedelta(minutes=settings.auth_lock_minutes),
    )


def get_journal(login_logs: LoginInfoServiceDep) -> LoginJournal:
    return LoginJournal(login_logs)


def get_email_login(
    users: UserServiceDep,
    codes: EmailCodeServiceDep,
    lockout: LoginLockoutDep,
) -> EmailLogin:
    return EmailLogin(users, codes, lockout)


def get_sms_login(
    users: UserServiceDep,
    codes: SmsCodeServiceDep,
    lockout: LoginLockoutDep,
) -> SmsLogin:
    return SmsLogin(users, codes, lockout)


def get_login_strategies(
    users: UserServiceDep,
    captcha: CaptchaServiceDep,
    lockout: LoginLockoutDep,
    email: EmailLoginDep,
    sms: SmsLoginDep,
) -> Mapping[GrantType, LoginStrategy[Any]]:
    """哪种登录方式由谁来认人。加一种登录方式，这里加一行。

    这张表就是 RuoYi 那句 `SpringUtils.getBean(grantType + "AuthStrategy")` 的全部内容，
    只不过写出来了：谁在表里一目了然，不用去猜容器里注册了什么。

    邮箱那一项走 `EmailLoginDep` 而不是在这里 new 一个，这样发码接口和登录接口拿到的是
    同一个实例——它俩共用"哪些地址能收到码"这条规则，各建一个迟早会配出两套。
    """
    return {
        GrantType.PASSWORD: PasswordLogin(users, captcha, lockout),
        GrantType.EMAIL: email,
        GrantType.SMS: sms,
    }


def get_auth_service(
    users: UserServiceDep,
    tenants: TenantServiceDep,
    clients: ClientServiceDep,
    journal: JournalDep,
    tokens: TokenRepositoryDep,
    strategies: LoginStrategiesDep,
    permissions: PermissionServiceDep,
) -> AuthService:
    settings = get_settings()
    return AuthService(
        users,
        tenants,
        clients,
        journal,
        tokens,
        strategies,
        permissions,
        access_ttl=timedelta(minutes=settings.auth_access_token_expire_minutes),
        max_devices=settings.auth_max_devices,
        exclusive_device_type=settings.auth_exclusive_device_type,
        track_last_seen=settings.auth_track_last_seen,
    )


def get_online_service(tokens: TokenRepositoryDep) -> OnlineService:
    return OnlineService(tokens)


def get_registration_service(
    users: UserServiceDep,
    tenants: TenantServiceDep,
    captcha: CaptchaServiceDep,
    journal: JournalDep,
    configs: ConfigServiceDep,
) -> RegistrationService:
    # 注册开关按租户存在参数表里，用例每次自己读；REGISTER_ENABLED 只在那张表里没有这个键名
    # 时兜底（接管已有库、或者 alembic stamp head 跳过了初始数据）
    return RegistrationService(
        users,
        tenants,
        captcha,
        journal,
        configs,
        register_enabled_default=get_settings().register_enabled,
    )


def get_bearer_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    """取出 Authorization: Bearer 里的令牌串。没带头、或者 scheme 不是 Bearer 都拿到 None。"""
    if credentials is None:
        raise NotAuthenticated("请求没有携带 Authorization 头")
    return credentials.credentials


def get_optional_bearer_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str | None:
    """同上，但没带头时给 None 而不是抛错。

    用它的是登出（理由见 `AuthService.logout`）和下面那个"登没登录都能调、登了多给一点"
    的可选会话。
    """
    return credentials.credentials if credentials is not None else None


def _sensitive_guard(session: AuthSession) -> SensitiveGuard:
    """按这次登录算出"哪些脱敏字段这个人能看明文"，交给序列化时刻调用。

    绑成闭包而不是每次查库：判定发生在 Pydantic 序列化一个字段的那一刻，那里既拿不到请求
    也不能 await。授权本来就是签发令牌时算好存进会话的，这里不引入新的数据来源。

    两处和 `require_perm` 不一样，都是故意的：

    空 perms 判成"只有管理员能看"，没有透给 `satisfies`。那边对空要求返回放行，接口鉴权下
    是对的（没声明就是不限），字段脱敏下正好反过来——不声明豁免条件的字段是最敏感的那批。

    管理员按身份特判，不是靠他手上的通配权限覆盖。承上一条：空 perms 根本走不到 `satisfies`，
    通配符再全也命中不了，不特判的话那些字段连超管都看不见。
    """
    privileged = _is_privileged(session)

    def can_see(perms: tuple[str, ...]) -> bool:
        if privileged:
            return True
        if not perms:
            return False
        return satisfies(session.permissions, perms, mode=Mode.OR)

    return can_see


def _is_privileged(session: AuthSession) -> bool:
    """这次登录是不是超管或者租户管理员。

    对应 RuoYi 的 `LoginHelper.isSuperAdmin() || isTenantAdmin()`。字段脱敏和数据权限都按它
    整体放行，两处必须是同一个判定，分成两份迟早会一边改一边不改。
    """
    roles = set(session.roles)
    return SUPER_ADMIN_ROLE_KEY in roles or (
        get_settings().tenant_enabled and TENANT_ADMIN_ROLE_KEY in roles
    )


async def _enter_data_scope(
    session: AuthSession, dynamic: DynamicTenantService, data_scopes: DataScopeService
) -> None:
    """把身份放进数据层的上下文：查询自动补租户条件和数据权限条件，写入自动填审计列，响应按
    权限脱敏。

    设在解析令牌这一步，因为这里是唯一确定"这次请求是谁"的地方。匿名接口不会走到这里，
    它们的查询一个租户条件都不带，得自己把租户当参数传（见 `infra/db/scoping.py`）；
    脱敏那一路匿名拿不到判定函数，等于全部字段按掩码输出。

    租户取的不一定是会话里那个：超管调过 `/system/tenant/dynamic/{tenantId}` 之后，后续请求
    都按他切过去的那家算。操作人不跟着变，审计列记的仍然是他本人。单租户部署下这一步不查
    redis，直接用会话里的租户。

    数据权限在这里解析一次而不是每条 SQL 现算（RuoYi 是后者）：拼条件那段是同步代码，里面
    await 不了。超管和"全部数据权限"这两种情况一条查询都不发，普通请求不为此付代价。

    不用复位：每个请求跑在自己的 task 上，上下文跟着 task 一起销毁。
    """
    tenant_id = await dynamic.effective_tenant_id(
        user_id=session.user_id, session_tenant_id=session.tenant_id
    )
    set_current_tenant_id(tenant_id)
    set_current_operator(Operator(user_id=session.user_id, dept_id=session.dept_id))
    set_guard(_sensitive_guard(session))
    # 租户上下文要先设好：解析里查部门子树、查角色授权的部门，那两条本身就该按租户隔离。
    set_current_data_scope(
        await data_scopes.resolve(
            user_id=session.user_id,
            dept_id=session.dept_id,
            roles=session.data_scopes,
            privileged=_is_privileged(session),
        )
    )


async def get_current_session(
    request: Request,
    token: BearerTokenDep,
    service: AuthServiceDep,
    dynamic: DynamicTenantServiceDep,
    data_scopes: DataScopeServiceDep,
) -> AuthSession:
    """当前请求是谁。需要登录的接口声明 `CurrentUserDep` 就有了。

    顺手把会话挂到 `request.state.user`，操作日志的"操作人"和"租户"从那里取
    （`core/operlog/route.py` 的 `oper_name` / `oper_tenant_id`）。挂在这里而不是写个
    中间件：中间件要为每个请求解一遍令牌，等于把认证做两遍，而且匿名接口白解。
    """
    session = await service.resolve(token)
    request.state.user = session
    await _enter_data_scope(session, dynamic, data_scopes)
    return session


async def get_optional_session(
    token: OptionalBearerTokenDep,
    service: AuthServiceDep,
    dynamic: DynamicTenantServiceDep,
    data_scopes: DataScopeServiceDep,
) -> AuthSession | None:
    """当前请求是谁，匿名就给 None。只有对外开放、但登录后能多看到一点内容的接口用它。

    令牌过期、被顶下线、伪造的，一律当成没登录：这类接口本来就不要凭据，为一张过期令牌回
    401 会让人在登录页上先被弹去登录页。真正需要身份的接口用 `CurrentUserDep`，那边照常抛。
    """
    if token is None:
        return None
    try:
        session = await service.resolve(token)
    except AuthError as exc:
        # 只在这里留一行：查"为什么这个人看到的是匿名视图"时要有据可依，而它不是故障。
        logger.debug("匿名视图：令牌未通过校验", reason=str(exc))
        return None

    await _enter_data_scope(session, dynamic, data_scopes)
    return session


async def caller_is_super_admin(session: OptionalUserDep, users: UserServiceDep) -> bool:
    """这次请求是不是超管发出的。匿名、令牌不认、普通账号都是 False。

    和 `SuperAdminDep` 的区别是它不挡人：用在"超管能多看到一些"的接口上，那里没有"进不去"
    这个结果。判定同样在 user 模块，只认 `id == 1`。
    """
    if session is None:
        return False
    return await users.is_super_admin(session.user_id)


async def get_super_admin(session: CurrentUserDep, users: UserServiceDep) -> AuthSession:
    """当前请求必须是超级管理员发出的，否则 403。

    卡的是"你是不是平台方"这个身份，不是某个能配给角色的权限点，所以它和 `require_perm`
    并列、不互相替代：租户管理那几条两个都挂，对齐 RuoYi 的 `@SaCheckRole(SUPER_ADMIN)` +
    `@SaCheckPermission`。判定本身在 user 模块（`ensure_super_admin`），只认 `id == 1`。

    每次调用多一次主键点查。挂它的都是低频的管理接口，不进普通请求的路径。
    """
    await users.ensure_super_admin(session.user_id)
    return session


async def get_effective_tenant_id(session: CurrentUserDep) -> str:
    """这次请求落在哪个租户上：超管切过动态租户就是切到的那家，否则是会话里那家。

    走 ORM 的查询不需要它，租户条件由 `infra/db/scoping.py` 的监听器自己从上下文补。**自己
    往 key 里拼租户段的地方要取它**：会话索引、登录失败计数都在 `global:` 命名空间下，
    redis 客户端不给这类 key 加租户段，租户是调用方传进去的那个参数。那里传
    `session.tenant_id` 的话，超管切到别家之后读写的仍然是自己那家。

    `session` 看着没用，它保证的是顺序：上下文在 `CurrentUserDep` 那条链的 `_enter_data_scope`
    里设，声明它才轮得到本函数在设完之后跑。
    """
    return require_current_tenant_id()


# 权限码贴在依赖函数上，给对账脚本用：遍历 app.routes 就能把全站声明过的码取出来，和
# sys_menu.perms 做双向 diff。藏在闭包里的话扫不出来。
PERM_CODES_ATTR = "__perm_codes__"
ROLE_KEYS_ATTR = "__role_keys__"


def require_perm(*codes: str, mode: Mode = Mode.AND) -> params.Depends:
    """声明这个接口要求哪些权限标识。对应 RuoYi 的 `@SaCheckPermission`。

        @router.get("/list", dependencies=[require_perm(PostPerm.LIST)])

    挂在路由的 `dependencies=` 而不是签名里：它只拦不返值，写进签名会留下一个没人用的
    参数。真要用身份的端点照常声明 `CurrentUserDep`——身份进签名，权限进 dependencies。

    授权是签发令牌时算好存进会话的，这里不查库。超管不特判，他手里那条通配符自然覆盖
    一切（见 `permission/matcher.py`）。

    多个码默认要求全都有，`mode=Mode.OR` 改成有其一即可。
    """
    required = tuple(str(code) for code in codes)

    async def check_permission(session: CurrentUserDep) -> None:
        if not satisfies(session.permissions, required, mode=mode):
            raise PermissionDenied(required, kind="权限")

    setattr(check_permission, PERM_CODES_ATTR, required)
    return Depends(check_permission)


async def _enter_self_view(session: CurrentUserDep) -> None:
    set_guard(lambda _perms: True)


def allow_self_view() -> params.Depends:
    """声明这个接口回的全是调用者自己的数据，脱敏字段一律给明文。

        router = APIRouter(..., dependencies=[allow_self_view()])

    个人中心要用：脱敏防的是看别人的，自己的手机号自己当然看得见，而字段上的 `Sensitive`
    只认权限、不认这一行属于谁。RuoYi 为同一个问题单开了一份不带注解的 ProfileUserVo，代价
    是同一个用户对象有两份契约要跟着改。

    **挂之前先确认这个接口一条别人的数据都不会回。** 它放行的是整个响应，里面但凡带上别人的
    记录，那些字段也跟着变明文。

    挂在 `dependencies=` 上，和 `require_perm` 一样只做副作用不返值。它依赖 `CurrentUserDep`，
    所以必定在 `_enter_data_scope` 设完之后才覆盖，顺序不用自己保证。
    """
    return Depends(_enter_self_view)


def require_role(*keys: str, mode: Mode = Mode.AND) -> params.Depends:
    """声明这个接口要求哪些角色标识。对应 RuoYi 的 `@SaCheckRole`。

    和 `require_perm` 并列而不是二选一：租户管理这类接口卡的是"必须是超管"这个身份，不是
    某一个权限点，RuoYi 那边同样两个注解一起挂。

    超管必定带着超管角色标识，哪怕没人给他挂过角色，见 `RoleService.keys_of_user`。
    """
    required = tuple(str(key) for key in keys)

    async def check_role(session: CurrentUserDep) -> None:
        if not satisfies(session.roles, required, mode=mode):
            raise PermissionDenied(required, kind="角色")

    setattr(check_role, ROLE_KEYS_ATTR, required)
    return Depends(check_role)


# --- 依赖别名 ---
#
# 全部集中在这里，上面只留 provider：读这个文件的人多半是来查"我该声明哪个 Dep"。
#
# 上面的函数签名也用这些别名，能这么写全靠文件顶上的 `from __future__ import annotations`：
# 注解存成字符串，def 执行时不查这些名字，FastAPI 到路由注册才拿本模块的 globals 解一遍，
# 那时它们早已就位。删掉那行 import，本模块 import 期就 NameError。


# --- 身份 ---

# 需要登录的接口一律声明它。除了拿到人，它还把租户和操作人放进数据层上下文，漏挂等于这个
# 端点的查询一个租户条件都不带（见 `_enter_data_scope`）
CurrentUserDep = Annotated[AuthSession, Depends(get_current_session)]

# 匿名也能调、登录后多看到一点内容的接口。令牌过期一律当匿名，不抛 401
OptionalUserDep = Annotated[AuthSession | None, Depends(get_optional_session)]

# 只有超管能进的接口，不是就 403。卡身份不卡权限点，和 `require_perm` 并列着挂，目前只有
# 租户管理那两组路由用它
SuperAdminDep = Annotated[AuthSession, Depends(get_super_admin)]

# 自己往 redis key 里拼租户段时用它取租户，不要用 `session.tenant_id` —— 那个不跟着动态租户走
EffectiveTenantDep = Annotated[str, Depends(get_effective_tenant_id)]

# 只问是不是超管、不挡人。用在"超管能多看到一些"的接口上，目前只有登录页的租户下拉框
SuperAdminFlagDep = Annotated[bool, Depends(caller_is_super_admin)]


# --- 用例入口 ---

# 登录、登出、续签、强退。WebSocket 和 SSE 握手时也拿它自己解令牌，那两条路走不了依赖注入
AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]

# 注册。REGISTER_ENABLED 关着的时候由它抛错，路由不做这个判断
RegistrationServiceDep = Annotated[RegistrationService, Depends(get_registration_service)]

# 在线列表和强退。用户模块以后加"停用账号"要立刻生效的话，声明的也是它
OnlineServiceDep = Annotated[OnlineService, Depends(get_online_service)]

# 解锁接口直接要它，所以它有自己的别名，不只是各个登录策略的构造参数
LoginLockoutDep = Annotated[LoginLockout, Depends(get_login_lockout)]

# 邮箱发码接口。和登录时用的是同一个实例，"哪些地址能收到码"这条规则各建一份迟早配出两套
EmailLoginDep = Annotated[EmailLogin, Depends(get_email_login)]

# 手机验证码发码接口，同上
SmsLoginDep = Annotated[SmsLogin, Depends(get_sms_login)]


# --- 请求信息 ---

# 要往登录日志里记 IP 和 User-Agent 的接口声明它
CallerDep = Annotated[Caller, Depends(get_caller)]

# 请求打在哪个域名上，登录页的租户下拉框据此过滤
RequestHostDep = Annotated[str | None, Depends(get_request_host)]

# 只要令牌串本身、不需要解出身份的接口，比如续签
BearerTokenDep = Annotated[str, Depends(get_bearer_token)]

# 同上但允许不带，登出用（没带令牌也得当成功返回）
OptionalBearerTokenDep = Annotated[str | None, Depends(get_optional_bearer_token)]


# --- 装配零件 ---
#
# 只给本文件的 provider 当参数用。路由不要直接声明它们：拿到的是仓储和裸表，
# 业务规则在 service 里，绕过去就散了。

TokenRepositoryDep = Annotated[TokenRepository, Depends(get_token_repository)]
JournalDep = Annotated[LoginJournal, Depends(get_journal)]
LoginStrategiesDep = Annotated[
    Mapping[GrantType, LoginStrategy[Any]], Depends(get_login_strategies)
]
