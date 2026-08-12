"""自助注册的用例编排。

和 service.py 分开，因为两边改动的理由不一样：注册关心开关、验证码和租户配额，登录关心
凭据和令牌，两者唯一的交集只是都往登录日志里记一笔。合在一起时 `AuthService` 要同时握着
验证码服务和令牌仓储，而其中任何一个都只有一半的方法用得上。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.tenant import tenant_scope
from app.modules.auth.exceptions import RegistrationDisabled
from app.modules.auth.journal import (
    REGISTER_MESSAGE,
    UNKNOWN_CALLER,
    Caller,
    LoginJournal,
    failure_message,
)
from app.modules.captcha.exceptions import CaptchaError
from app.modules.captcha.service import CaptchaService
from app.modules.config.constants import REGISTER_USER_KEY
from app.modules.config.service import ConfigService
from app.modules.logininfor.constants import LoginStatus
from app.modules.tenant.service import TenantService
from app.modules.user.service import UserService


@dataclass(frozen=True, slots=True, kw_only=True)
class Registration:
    """注册一个账号要的东西。

    和 `api/v1/schemas/register_request.py` 分开的理由，同 `credentials/`：那边是对外
    契约，这边跟着用例走。
    """

    tenant_id: str
    username: str
    password: str
    # 验证码关掉时不传。开着却没传，落到 verify 里就是查不到答案。
    captcha_id: str | None = None
    captcha_answer: str | None = None


@dataclass(frozen=True, slots=True)
class RegisteredAccount:
    """注册出来的账号。注册不发令牌，调用方拿到之后自己去登录。"""

    user_id: int
    username: str


class RegistrationService:
    def __init__(
        self,
        users: UserService,
        tenants: TenantService,
        captcha: CaptchaService,
        journal: LoginJournal,
        configs: ConfigService,
        *,
        register_enabled_default: bool,
    ) -> None:
        self._users = users
        self._tenants = tenants
        self._captcha = captcha
        self._journal = journal
        self._configs = configs
        # 参数表里没有 sys.account.registerUser 时用的兜底，取自 REGISTER_ENABLED
        self._register_enabled_default = register_enabled_default

    async def register(
        self, registration: Registration, *, caller: Caller = UNKNOWN_CALLER
    ) -> RegisteredAccount:
        """自助注册。

        校验顺序是有意的：先看开关，再验验证码，最后才查库。反过来的话，一个关着注册的
        部署仍然会为每个匿名请求跑几条 SQL。开关本身走参数缓存，命中时是一次 redis GET。

        验证码验过就作废了，后面任何一步失败，用户都得换一张新图重来。这是"一张验证码只能
        用一次"的直接后果，不是缺陷。
        """
        if not await self._enabled_for(registration.tenant_id):
            raise RegistrationDisabled()

        if self._captcha.enabled:
            try:
                # 开着验证码却没传，落到 verify 里就是查不到答案，报"验证码已失效"
                await self._captcha.verify(
                    registration.captcha_id or "", registration.captcha_answer or ""
                )
            except CaptchaError as exc:
                # 只有验证码这一种失败进登录日志，注册关着、配额满、账号名被占都不记，跟
                # RuoYi 的 SysRegisterService 一致（它那两处 recordLogininfor 也只在
                # validateCaptcha 里）。文案就是发给用户的那一句，和登录时验证码错的那条
                # 一模一样，表里看不出这行是注册来的还是登录来的。
                #
                # 只 catch 验证码自己的异常。放宽到 Exception 的话，verify 期间 redis 挂了
                # 也会记一行，而那种异常没有映射，msg 走的是兜底的"登录失败"——一次注册尝试
                # 记成这句，看着就是脏数据。登录那条路宽 catch 是因为它要记下所有失败。
                await self._journal.record(
                    tenant_id=registration.tenant_id,
                    username=registration.username,
                    status=LoginStatus.FAIL,
                    message=failure_message(exc),
                    caller=caller,
                )
                raise

        used = await self._users.count_in_tenant(registration.tenant_id)
        await self._tenants.ensure_can_accept_new_user(registration.tenant_id, used)

        user_id = await self._users.register(
            tenant_id=registration.tenant_id,
            username=registration.username,
            password=registration.password,
        )
        await self._journal.record(
            tenant_id=registration.tenant_id,
            username=registration.username,
            status=LoginStatus.SUCCESS,
            message=REGISTER_MESSAGE,
            caller=caller,
        )
        return RegisteredAccount(user_id=user_id, username=registration.username)

    async def _enabled_for(self, tenant_id: str) -> bool:
        """这家租户开没开自助注册。

        参数表按租户存，而注册发生在拿到身份之前，数据层的租户上下文还没设：直接读的话查询
        一个租户条件都不补、缓存 key 也少一段租户号，读到的是随便哪家的那一行。租户编号只有
        请求体里这一个来源，所以自己圈出来。
        """
        with tenant_scope(tenant_id):
            return await self._configs.flag_of(
                REGISTER_USER_KEY, default=self._register_enabled_default
            )
