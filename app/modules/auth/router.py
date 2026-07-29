"""认证路由。

和验证码模块共用 /auth 前缀，FastAPI 按完整路径匹配，不冲突。

`/getUserInfo`、`/refreshToken` 这两个路径是驼峰，不是笔误：前端 skyroc-admin 的 `AUTH_URLS`
里写死的就是它们，改成别的写法要两个仓库一起发版。

接口层只做三件事：解析入参、调用例、转响应。注册开没开、验证码验不验、令牌认不认，都在
service 里。
"""

from __future__ import annotations

from http import HTTPStatus

from fastapi import APIRouter, Request

from app.core.crypto import CryptoRoute, api_encrypt
from app.core.operlog import BusinessType, OperLogRoute, oper_log
from app.core.operlog.route import client_ip
from app.core.response import R
from app.modules.auth.dependencies import AuthServiceDep, BearerTokenDep, CurrentUserDep
from app.modules.auth.schemas import (
    LoginRequest,
    LoginTokenResponse,
    RefreshTokenRequest,
    RegisterRequest,
    RegisterResponse,
    UserInfoResponse,
)


class SecureRoute(CryptoRoute, OperLogRoute):
    """先解密再采集操作日志。两个 Route 都是包一层再调 super()，反过来继承的话日志里记的是密文。"""


# route_class 不从父路由继承，每个 router 都要自己声明
router = APIRouter(prefix="/auth", tags=["auth"], route_class=SecureRoute)


@router.post("/login", response_model=R[LoginTokenResponse], summary="账号密码登录")
# 密码不该出现在浏览器 devtools、网关日志和抓包里。开着它就必须配 API_CRYPTO_PRIVATE_KEY，
# 前端对应 fetchLogin 的 encrypt: true，两边同时开或同时关。
@api_encrypt()
# password 和 token 都按子串命中全局敏感字段名单，请求体和响应体进操作日志时都已经是掩码
@oper_log("用户认证", business_type=BusinessType.OTHER)
async def login(
    body: LoginRequest, request: Request, service: AuthServiceDep
) -> R[LoginTokenResponse]:
    return R.ok(await service.login(body, client_ip=client_ip(request)), msg="登录成功")


@router.post("/logout", response_model=R[None], summary="退出登录")
@oper_log("用户认证", business_type=BusinessType.OTHER)
async def logout(token: BearerTokenDep, service: AuthServiceDep) -> R[None]:
    await service.logout(token)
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
# password 按子串命中全局敏感字段名单，操作日志里记的是掩码，不用再列进 exclude_params
@oper_log("用户注册", business_type=BusinessType.INSERT)
async def register(body: RegisterRequest, service: AuthServiceDep) -> R[RegisterResponse]:
    return R.ok(await service.register(body), msg="注册成功")
