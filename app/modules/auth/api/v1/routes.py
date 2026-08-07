"""认证路由。

和验证码模块共用 /auth 前缀，FastAPI 按完整路径匹配，不冲突。

`/getUserInfo`、`/refreshToken` 这两个路径是驼峰，不是笔误：前端 skyroc-admin 的 `AUTH_URLS`
里写死的就是它们，改成别的写法要两个仓库一起发版。

接口层只做三件事：解析入参、调用例、转响应。注册开没开、验证码验不验、令牌认不认，都在
service 里。

用例收发的都是 `credentials/` / `registration.py` / `online.py` 里的内部类型，这里那几行
`to_*()` / `from_*()` 就是契约和用例之间的全部接触面。出 v2 时新建一个 `api/v2/`，
`service.py` 一行不用动。
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.core.crypto import CryptoRoute, api_encrypt
from app.core.operlog import BusinessType, OperLogRoute, oper_log
from app.core.pagination import Page
from app.core.response import R
from app.modules.auth.api.deps import (
    AuthServiceDep,
    CallerDep,
    CurrentUserDep,
    EmailLoginDep,
    LoginLockoutDep,
    OptionalBearerTokenDep,
    RegistrationServiceDep,
    RequestHostDep,
    SmsLoginDep,
    SuperAdminDep,
    SuperAdminFlagDep,
    TenantServiceDep,
)
from app.modules.auth.api.v1.schemas import (
    EmailCodeRequest,
    LoginRequest,
    LoginTenantResponse,
    LoginTokenResponse,
    OnlineQuery,
    RefreshTokenRequest,
    RegisterRequest,
    RegisterResponse,
    SmsCodeRequest,
    UserInfoResponse,
    UserOnline,
)


class SecureRoute(CryptoRoute, OperLogRoute):
    """先解密再采集操作日志。两个 Route 都是包一层再调 super()，反过来继承的话日志里记的是密文。"""


# 登录、登出、注册**故意不标 @oper_log**：这三件事已经进了登录日志（sys_logininfor），那张表
# 的字段就是为它们设计的——客户端、浏览器、操作系统、失败原因，操作日志一样都没有，而
# oper_name 在登录时还没有身份可填，只会是空的。两边都记等于同一件事写两张表，还得同时维护。
# RuoYi 同理：AuthController 上一个 @Log 都没有。
#
# 发码接口保留：它记的是"谁的邮箱或手机号在什么时候被请求发码"，登录日志不覆盖这件事。


# route_class 不从父路由继承，每个 router 都要自己声明
router = APIRouter(prefix="/auth", tags=["auth"], route_class=SecureRoute)


# 查询接口不标 @oper_log
@router.get("/tenant/list", response_model=R[LoginTenantResponse], summary="登录页的租户下拉框")
async def list_login_tenants(
    host: RequestHostDep, super_admin: SuperAdminFlagDep, tenants: TenantServiceDep
) -> R[LoginTenantResponse]:
    """能选哪几家租户登录。不需要令牌，带了令牌且是超管的话看到的是全部租户。

    挑哪几家的规则在 tenant 模块，这里只把请求里的两个事实（打在哪个域名上、调用方是不是
    超管）取好传过去。
    """
    choices = await tenants.list_choices(host=host, unrestricted=super_admin)
    return R.ok(LoginTenantResponse.from_choices(choices))


@router.post("/login", response_model=R[LoginTokenResponse], summary="登录")
# 密码不该出现在浏览器 devtools、网关日志和抓包里。开着它就必须配 API_CRYPTO_PRIVATE_KEY，
# 前端对应 fetchLogin 的 encrypt: true，两边同时开或同时关。
@api_encrypt()
async def login(
    body: LoginRequest, caller: CallerDep, service: AuthServiceDep
) -> R[LoginTokenResponse]:
    """账号密码或邮箱验证码登录，按 `grantType` 分派，两种方式的响应体一样。"""
    tokens = await service.login(body.to_credentials(), caller=caller)
    return R.ok(LoginTokenResponse.from_tokens(tokens), msg="登录成功")


@router.post("/email/code", response_model=R[None], summary="发送邮箱登录验证码")
# 标了增：这是个会往外发信、有成本也可能被滥用的动作，出问题要查得到是谁在什么时候发的。
# 验证码本身不会进日志，它在响应体里根本不存在。
@oper_log("用户认证", business_type=BusinessType.INSERT)
async def send_email_code(body: EmailCodeRequest, email_login: EmailLoginDep) -> R[None]:
    """给邮箱发登录验证码。地址没注册时也回成功，不告诉调用方存不存在。"""
    await email_login.send_code(body.email, tenant_id=body.tenant_id)
    return R.ok(msg="验证码已发送")


@router.post("/sms/code", response_model=R[None], summary="发送手机登录验证码")
# 标了增，理由同邮箱发码，而且短信是按条计费的：出账单纠纷时要查得到是谁在什么时候发的。
@oper_log("用户认证", business_type=BusinessType.INSERT)
async def send_sms_code(body: SmsCodeRequest, sms_login: SmsLoginDep) -> R[None]:
    """给手机号发登录验证码。号码没注册时也回成功，不告诉调用方存不存在。"""
    await sms_login.send_code(body.phone, tenant_id=body.tenant_id)
    return R.ok(msg="验证码已发送")


@router.post("/logout", response_model=R[None], summary="退出登录")
# 令牌可选：过期或没带都照样回成功，判断在 service 里
async def logout(
    token: OptionalBearerTokenDep, caller: CallerDep, service: AuthServiceDep
) -> R[None]:
    await service.logout(token, caller=caller)
    return R.ok(msg="退出成功")


# 不标 @oper_log：每张访问令牌到期都会调一次，记下来只会把日志表撑爆。它也不是用户的动作，
# 真正要审计的那次登录已经记在上面了。
@router.post("/refreshToken", response_model=R[LoginTokenResponse], summary="续签令牌")
async def refresh_token(
    body: RefreshTokenRequest, service: AuthServiceDep
) -> R[LoginTokenResponse]:
    return R.ok(LoginTokenResponse.from_tokens(await service.refresh(body.refresh_token)))


# 查询接口不标 @oper_log
@router.get("/getUserInfo", response_model=R[UserInfoResponse], summary="当前登录用户")
async def get_user_info(session: CurrentUserDep) -> R[UserInfoResponse]:
    return R.ok(UserInfoResponse.from_session(session))


# 查询接口不标 @oper_log
@router.get("/online", response_model=R[list[UserOnline]], summary="我的在线设备")
async def list_online(session: CurrentUserDep, service: AuthServiceDep) -> R[list[UserOnline]]:
    """当前账号还登着的设备，最近登录的排在前面，`isCurrent` 标出本机。"""
    devices = await service.list_devices(session)
    return R.ok([UserOnline.from_device(online, session) for online in devices])


# 带固定路径的几条都要声明在 /online/{token_id} 前面：FastAPI 按声明顺序匹配，反过来的话
# others、all、user 会被当成一个 sid 传进去，然后什么都踢不掉。
@router.delete("/online/others", response_model=R[int], summary="下线其他设备")
@oper_log("用户认证", business_type=BusinessType.FORCE)
async def kick_other_devices(session: CurrentUserDep, service: AuthServiceDep) -> R[int]:
    """下线除本机之外的所有设备，返回下线了几台。改完密码、发现账号被别人用着的时候用它。"""
    return R.ok(await service.kick_other_devices(session), msg="已下线其他设备")


# 查询接口不标 @oper_log
@router.get("/online/all", response_model=R[Page[UserOnline]], summary="全站在线会话")
async def list_tenant_online(
    query: Annotated[OnlineQuery, Query()], admin: SuperAdminDep, service: AuthServiceDep
) -> R[Page[UserOnline]]:
    """本租户所有还在线的会话，最近登录的在前。租户取自调用者自己的会话。

    分页和筛选条件都在 `OnlineQuery` 一个模型里，不能拆成几个参数，理由见那个类。
    """
    page = await service.list_tenant_devices(admin.tenant_id, query.to_filter())
    return R.ok(
        Page.of(
            [UserOnline.from_device(online) for online in page.records],
            total=page.total,
            query=query,
        )
    )


@router.delete("/online/all/{token_id}", response_model=R[None], summary="强退指定会话")
@oper_log("用户认证", business_type=BusinessType.FORCE)
async def kick_session(token_id: str, admin: SuperAdminDep, service: AuthServiceDep) -> R[None]:
    """强退别人的某一台设备，`token_id` 取自 `GET /auth/online/all` 的同一行。

    挂在 /online/all 下面是因为它踢的就是那张表里的一行；`/online/{token_id}` 是用户下线
    自己的设备，只认自己名下的 sid，两条路的权限和范围都不一样。
    """
    await service.kick_session(admin.tenant_id, token_id)
    return R.ok(msg="已强制下线")


# 查询接口不标 @oper_log
@router.get(
    "/online/user/{user_id}",
    response_model=R[list[UserOnline]],
    summary="某账号的在线设备",
)
async def list_user_online(
    user_id: int, admin: SuperAdminDep, service: AuthServiceDep
) -> R[list[UserOnline]]:
    """管理端查别人的在线设备。只能查本租户的账号——`tenant_id` 取自调用者自己的会话。"""
    devices = await service.list_user_devices(admin.tenant_id, user_id)
    return R.ok([UserOnline.from_device(online) for online in devices])


@router.delete("/online/user/{user_id}", response_model=R[int], summary="强退某个账号")
@oper_log("用户认证", business_type=BusinessType.FORCE)
async def kick_user(user_id: int, admin: SuperAdminDep, service: AuthServiceDep) -> R[int]:
    """把一个账号的全部设备下线，返回下线了几台。停用账号时也该调这个用例。"""
    return R.ok(await service.kick_user(admin.tenant_id, user_id), msg="已强制下线")


@router.delete("/lockout/{identity}", response_model=R[bool], summary="解锁被锁定的账号")
@oper_log("账户解锁", business_type=BusinessType.OTHER)
async def unlock_account(
    identity: Annotated[str, Path(min_length=1, max_length=255, description="账号名/邮箱/手机号")],
    admin: SuperAdminDep,
    lockout: LoginLockoutDep,
) -> R[bool]:
    """把连续输错攒下的失败计数抹掉，返回原来锁没锁着。

    对应 RuoYi 的 `GET /monitor/logininfor/unlock/{userName}`。挪到 auth 下面是因为计数器归
    这里；用 DELETE 是因为它删的就是那个 key，GET 不该改状态。

    `identity` 是"登录时填的那个串"：密码登录是账号名，邮箱和短信登录分别是邮箱和手机号，
    三种方式各按自己的身份计数。租户取自调用者自己的会话，传不了别家的。
    """
    return R.ok(await lockout.unlock(admin.tenant_id, identity), msg="解锁成功")


@router.delete("/online/{token_id}", response_model=R[None], summary="下线指定设备")
@oper_log("用户认证", business_type=BusinessType.FORCE)
async def kick_device(token_id: str, session: CurrentUserDep, service: AuthServiceDep) -> R[None]:
    """下线自己名下的某一台设备。那台不在了、或者根本不是自己的，一样回成功。"""
    await service.kick_device(session, token_id)
    return R.ok(msg="已下线该设备")


@router.post(
    "/register",
    response_model=R[RegisterResponse],
    status_code=HTTPStatus.CREATED,
    summary="用户注册",
)
async def register(
    body: RegisterRequest, caller: CallerDep, service: RegistrationServiceDep
) -> R[RegisterResponse]:
    account = await service.register(body.to_registration(), caller=caller)
    return R.ok(RegisterResponse.from_account(account), msg="注册成功")
