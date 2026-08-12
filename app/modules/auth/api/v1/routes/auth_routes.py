"""登录、登出、续签、发码、注册、解锁。

`/refreshToken` 这个路径是驼峰，不是笔误：前端 skyroc-admin 的 `AUTH_URLS` 里写死的就是它，
改成别的写法要两个仓库一起发版。

"当前登录用户"不在这里，在 `/system/user/getInfo`（user 模块）：那份响应体要带角色和菜单
按钮，数据在 user / role / menu 那边，放 auth 会把三个模块反向拖进来。
"""

from __future__ import annotations

from datetime import timedelta
from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends, Path

from app.api.ratelimit import rate_limit
from app.core.crypto import api_encrypt
from app.core.operlog import BusinessType, oper_log
from app.core.response import R
from app.modules.auth.api.v1.routes.secure_route import SecureRoute
from app.modules.auth.api.v1.schemas import (
    EmailCodeRequest,
    LoginRequest,
    LoginTenantResponse,
    LoginTokenResponse,
    RefreshTokenRequest,
    RegisterRequest,
    RegisterResponse,
    SmsCodeRequest,
)
from app.modules.auth.dependencies import (
    AuthServiceDep,
    CallerDep,
    EffectiveTenantDep,
    EmailLoginDep,
    LoginLockoutDep,
    OptionalBearerTokenDep,
    RegistrationServiceDep,
    RequestHostDep,
    SmsLoginDep,
    SuperAdminFlagDep,
    TenantServiceDep,
    require_perm,
)
from app.modules.logininfor.constants import LoginInfoPerm

# 登录、登出、注册**故意不标 @oper_log**：这三件事已经进了登录日志（sys_logininfor），那张表
# 的字段就是为它们设计的——客户端、浏览器、操作系统、失败原因，操作日志一样都没有，而
# oper_name 在登录时还没有身份可填，只会是空的。两边都记等于同一件事写两张表，还得同时维护。
#
# 发码接口保留：它记的是"谁的邮箱或手机号在什么时候被请求发码"，登录日志不覆盖这件事。

# 前缀和 tags 挂在 `__init__.py` 的父路由上，route_class 不从父路由继承，要自己声明
router = APIRouter(route_class=SecureRoute)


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


@router.post(
    "/login",
    response_model=R[LoginTokenResponse],
    summary="登录",
    # 连错锁定（LoginLockout）按账号计数，换个账号就是一份新的额度，拿账号字典轮着试的机器人
    # 绕得开它；这条按 IP 算，绕不开。两条盯的不是同一件事，都要有。
    dependencies=[Depends(rate_limit("login_ip", limit=10, window=timedelta(minutes=5)))],
)
# 密码不该出现在浏览器 devtools、网关日志和抓包里。开着它就必须配 API_CRYPTO_PRIVATE_KEY，
# 前端对应 fetchLogin 的 encrypt: true，两边同时开或同时关。
@api_encrypt()
async def login(
    body: LoginRequest, caller: CallerDep, service: AuthServiceDep
) -> R[LoginTokenResponse]:
    """账号密码或邮箱验证码登录，按 `grantType` 分派，两种方式的响应体一样。"""
    tokens = await service.login(body.to_credentials(), caller=caller)
    return R.ok(LoginTokenResponse.from_tokens(tokens), msg="登录成功")


@router.post(
    "/email/code",
    response_model=R[None],
    summary="发送邮箱登录验证码",
    # emailcode 模块里那道 60 秒冷却按邮箱算，挡的是同一个人狂点发送；换一个地址就是一份新的
    # 冷却位，一个 IP 拿着地址列表照样能一直发信。这条按 IP 算，堵的是后一条路。
    dependencies=[Depends(rate_limit("email_code_ip", limit=5, window=timedelta(minutes=1)))],
)
# 标了增：这是个会往外发信、有成本也可能被滥用的动作，出问题要查得到是谁在什么时候发的。
# 验证码本身不会进日志，它在响应体里根本不存在。
@oper_log("用户认证", business_type=BusinessType.INSERT)
async def send_email_code(body: EmailCodeRequest, email_login: EmailLoginDep) -> R[None]:
    """给邮箱发登录验证码。地址没注册时也回成功，不告诉调用方存不存在。"""
    await email_login.send_code(body.email, tenant_id=body.tenant_id)
    return R.ok(msg="验证码已发送")


@router.post(
    "/sms/code",
    response_model=R[None],
    summary="发送手机登录验证码",
    # 理由同邮箱发码，而且短信是按条计费的：换着号码刷出来的账单是真金白银。
    # 两个动作名分开，短信被刷满了不该连带把邮箱那条也停掉。
    dependencies=[Depends(rate_limit("sms_code_ip", limit=5, window=timedelta(minutes=1)))],
)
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


@router.delete(
    "/lockout/{identity}",
    response_model=R[bool],
    # 码是登录日志那一组的：RuoYi 的解锁接口挂在 SysLogininforController 上，这里只是把
    # 端点搬到了计数器所在的模块
    dependencies=[require_perm(LoginInfoPerm.UNLOCK)],
    summary="解锁被锁定的账号",
)
@oper_log("账户解锁", business_type=BusinessType.OTHER)
async def unlock_account(
    identity: Annotated[str, Path(min_length=1, max_length=255, description="账号名/邮箱/手机号")],
    tenant_id: EffectiveTenantDep,
    lockout: LoginLockoutDep,
) -> R[bool]:
    """把连续输错攒下的失败计数抹掉，返回原来锁没锁着。

    对应 RuoYi 的 `GET /monitor/logininfor/unlock/{userName}`。挪到 auth 下面是因为计数器归
    这里；用 DELETE 是因为它删的就是那个 key，GET 不该改状态。

    `identity` 是"登录时填的那个串"：密码登录是账号名，邮箱和短信登录分别是邮箱和手机号，
    三种方式各按自己的身份计数。租户不收参数，只解得开当前租户的锁。

    租户取当前生效的那个而不是会话上的：计数器 key 自己带租户段，两家撞上同名账号（`admin`、
    或者同一个手机号）时，拿会话那个会去抹自己家那条计数，而目标账号还锁着。
    """
    return R.ok(await lockout.unlock(tenant_id, identity), msg="解锁成功")


@router.post(
    "/register",
    response_model=R[RegisterResponse],
    status_code=HTTPStatus.CREATED,
    summary="用户注册",
)
# 理由同登录：这里提交的也是密码明文。客户端要同时改成发密文，只改一边的话注册全线 400。
@api_encrypt()
async def register(
    body: RegisterRequest, caller: CallerDep, service: RegistrationServiceDep
) -> R[RegisterResponse]:
    account = await service.register(body.to_registration(), caller=caller)
    return R.ok(RegisterResponse.from_account(account), msg="注册成功")
