"""认证路由。

和验证码模块共用 /auth 前缀，FastAPI 按完整路径匹配，不冲突。

`/getUserInfo`、`/refreshToken` 这两个路径是驼峰，不是笔误：前端 skyroc-admin 的 `AUTH_URLS`
里写死的就是它们，改成别的写法要两个仓库一起发版。

接口层只做三件事：解析入参、调用例、转响应。注册开没开、验证码验不验、令牌认不认，都在
service 里。
"""

from __future__ import annotations

from http import HTTPStatus

from fastapi import APIRouter

from app.core.crypto import CryptoRoute, api_encrypt
from app.core.operlog import BusinessType, OperLogRoute, oper_log
from app.core.response import R
from app.modules.auth.dependencies import (
    AuthServiceDep,
    BearerTokenDep,
    CallerDep,
    CurrentUserDep,
    EmailLoginDep,
    RegistrationServiceDep,
)
from app.modules.auth.schemas import (
    EmailCodeRequest,
    LoginRequest,
    LoginTokenResponse,
    RefreshTokenRequest,
    RegisterRequest,
    RegisterResponse,
    UserInfoResponse,
)


class SecureRoute(CryptoRoute, OperLogRoute):
    """先解密再采集操作日志。两个 Route 都是包一层再调 super()，反过来继承的话日志里记的是密文。"""


# 登录、登出、注册**故意不标 @oper_log**：这三件事已经进了登录日志（sys_logininfor），那张表
# 的字段就是为它们设计的——客户端、浏览器、操作系统、失败原因，操作日志一样都没有，而
# oper_name 在登录时还没有身份可填，只会是空的。两边都记等于同一件事写两张表，还得同时维护。
# RuoYi 同理：AuthController 上一个 @Log 都没有。
#
# 发码接口保留：它记的是"谁的邮箱在什么时候被请求发码"，登录日志不覆盖这件事。


# route_class 不从父路由继承，每个 router 都要自己声明
router = APIRouter(prefix="/auth", tags=["auth"], route_class=SecureRoute)


@router.post("/login", response_model=R[LoginTokenResponse], summary="登录")
# 密码不该出现在浏览器 devtools、网关日志和抓包里。开着它就必须配 API_CRYPTO_PRIVATE_KEY，
# 前端对应 fetchLogin 的 encrypt: true，两边同时开或同时关。
@api_encrypt()
async def login(
    body: LoginRequest, caller: CallerDep, service: AuthServiceDep
) -> R[LoginTokenResponse]:
    """账号密码或邮箱验证码登录，按 `grantType` 分派，两种方式的响应体一样。"""
    return R.ok(await service.login(body, caller=caller), msg="登录成功")


@router.post("/email/code", response_model=R[None], summary="发送邮箱登录验证码")
# 标了增：这是个会往外发信、有成本也可能被滥用的动作，出问题要查得到是谁在什么时候发的。
# 验证码本身不会进日志，它在响应体里根本不存在。
@oper_log("用户认证", business_type=BusinessType.INSERT)
async def send_email_code(body: EmailCodeRequest, email_login: EmailLoginDep) -> R[None]:
    """给邮箱发登录验证码。地址没注册时也回成功，不告诉调用方存不存在。"""
    await email_login.send_code(body)
    return R.ok(msg="验证码已发送")


@router.post("/logout", response_model=R[None], summary="退出登录")
async def logout(token: BearerTokenDep, caller: CallerDep, service: AuthServiceDep) -> R[None]:
    await service.logout(token, caller=caller)
    return R.ok(msg="退出成功")


# 不标 @oper_log：每张访问令牌到期都会调一次，记下来只会把日志表撑爆。它也不是用户的动作，
# 真正要审计的那次登录已经记在上面了。
@router.post("/refreshToken", response_model=R[LoginTokenResponse], summary="续签令牌")
async def refresh_token(
    body: RefreshTokenRequest, service: AuthServiceDep
) -> R[LoginTokenResponse]:
    return R.ok(await service.refresh(body.refresh_token))


# 查询接口不标 @oper_log
@router.get("/getUserInfo", response_model=R[UserInfoResponse], summary="当前登录用户")
async def get_user_info(session: CurrentUserDep) -> R[UserInfoResponse]:
    return R.ok(UserInfoResponse.from_session(session))


@router.post(
    "/register",
    response_model=R[RegisterResponse],
    status_code=HTTPStatus.CREATED,
    summary="用户注册",
)
async def register(
    body: RegisterRequest, caller: CallerDep, service: RegistrationServiceDep
) -> R[RegisterResponse]:
    return R.ok(await service.register(body, caller=caller), msg="注册成功")
