# auth

认证上下文。对应 RuoYi 的 `AuthController` + `SysLoginService` + `SysRegisterService`。

已经做完：账号密码登录、邮箱验证码登录、登出、令牌续签、当前用户、注册。第三方登录、
短信登录、租户下拉框还没有。

## 对外入口

| 接口 | 说明 |
| --- | --- |
| `POST /auth/login` | 登录，按 `grantType` 分派，返回 `token` + `refreshToken` |
| `POST /auth/email/code` | 给邮箱发登录验证码 |
| `POST /auth/logout` | 退出登录，两张令牌一起作废 |
| `POST /auth/refreshToken` | 拿刷新令牌换一对新的 |
| `GET /auth/getUserInfo` | 当前登录用户，需要带令牌 |
| `POST /auth/register` | 自助注册，成功返回新账号的 `user_id` 和 `username` |

模块内的用例入口有两个：`service.py` 的 `AuthService`（登录、登出、续签、解析令牌）和
`registration.py` 的 `RegistrationService`（自助注册）。分开是因为两边改动的理由不一样，
交集只有"都往登录日志里记一笔"；合在一起时 `AuthService` 要同时握着验证码服务和令牌仓储，
而其中任何一个都只有一半方法用得上。

发邮箱验证码不在这两个里，它是 `strategies.py` 的 `EmailLogin.send_code()` —— 挑战由谁发出、
由谁判对错是同一个决定，拆开写迟早配出两套规则。

图形验证码在 `modules/captcha`，`GET /auth/code` 由那个模块提供；邮箱验证码的生成和投递在
`modules/emailcode`。三者共用 `/auth` 前缀。

**别的模块要"当前登录的是谁"，声明 `dependencies.py` 的 `CurrentUserDep`**，拿到的是
`AuthSession`（`user_id` / `tenant_id` / `username` / `nickname`）。它和 `service.py` 一样是
本模块的对外入口，其余文件不要 import。

```python
from app.modules.auth.dependencies import CurrentUserDep


@router.post("/orders")
async def create_order(body: CreateOrderRequest, me: CurrentUserDep) -> R[OrderResponse]: ...
```

## 字段名为什么是两套

登录这几个接口是**驼峰**，注册是**蛇形**。不是笔误，也不打算统一。

登录对齐的是前端 skyroc-admin 的 `Api.Auth`：它把登录表单对象直接发过来
（`{ userName, password }`），也直接按 `token` / `refreshToken` / `userId` 取值，中间没有
任何大小写转换。`/getUserInfo`、`/refreshToken` 这两个驼峰路径同理，写死在前端的
`AUTH_URLS` 里。注册当时没有现成的前端契约，对齐的是 RuoYi `RegisterBody`。

把哪一边改成另一边，都是单方面破坏一个已经在用的调用方。

## 登录响应为什么只有四个字段

RuoYi 的 `LoginVo` 声明了七个，这里只取两个（`expire_in` / `refresh_expire_in` 换成驼峰），
其余三个不要。逐个说明，省得下次有人再照着抄一遍：

| RuoYi 字段 | 这里 | 为什么 |
| --- | --- | --- |
| `access_token` | `token` | 名字跟前端 `Api.Auth.LoginToken` 走 |
| `refresh_token` | `refreshToken` | 同上。**RuoYi 自己从来没给这个字段赋过值**，它靠 sa-token 自动续期 |
| `expire_in` | `expiresIn` | 要。不给的话客户端只能等一次 401 才知道该续签 |
| `refresh_expire_in` | `refreshExpiresIn` | 要。RuoYi 没赋过值，但这里真的实现了刷新令牌，它是有意义的 |
| `client_id` | 无 | 请求里带上来的，原样回给调用方它自己没有新信息。前端也不读这个字段 |
| `openid` | 无 | 只有微信小程序登录会填。没接第三方登录 |
| `scope` | 无 | **RuoYi 里也从没赋过值**，恒为 null |

判据是"这个字段现在有真实的值可填吗"。填不出来就不要留着占位：一个恒为 `null` 的字段，
调用方分不清是"这次没有"还是"永远没有"，只能两种都兼容。

## 登录要带 clientId 和 grantType

两个都是**必填**，和 RuoYi `LoginBody` 一致：

```json
{ "userName": "alice", "password": "...", "clientId": "e5cd7e48...", "grantType": "password" }
```

`clientId` 对应 `sys_client.client_id`，一行就是一个端（PC 后台、App、小程序）。校验交给
`ClientService.ensure_grant_allowed()`：客户端要存在、开通了这种授权类型、没被停用。三条都
是登录之前的事，账号密码对不对不影响结论。

`grantType` 决定这次走哪条认证流程，目前认 `password` 和 `email`，传别的值是 422。

**给默认值会让这两个字段失去意义**：新接进来的端不传就被当成 PC 端，而"这次登录是从哪个端
来的"正是它们唯一的用处。代价是前端的登录参数要跟着加这两个字段，否则拿到 422。

## 登录方式怎么分派，怎么加一种

对应 RuoYi 的 `IAuthStrategy`：它拿 `grantType + "AuthStrategy"` 去 Spring 容器里找 bean，
找不到就报"授权类型不正确"。支持哪几种由注册进去的实现决定，`AuthController` 里没有清单。
这里保留那个性质，换了两个更适合 Python 的零件：

**分派用请求体的可辨识联合**（`schemas.py`）：

```python
LoginRequest = Annotated[
    PasswordLoginRequest | EmailLoginRequest,
    Field(discriminator="grant_type"),
]
```

每种方式各自声明自己的必填字段，`grantType` 不认识直接 422，报错里还会把认得的 tag 列出来。
比 RuoYi 那句 `containsBean` 早一步：不用进用例就挡下了，而且 OpenAPI 会渲染成带
`discriminator` 的 `oneOf`，Swagger 上能按类型切换表单。

**认人用策略注册表**（`strategies.py` + `dependencies.py` 的 `get_login_strategies`）。策略
只负责**各方式真正不同的那一步**：验它自己的挑战、把凭据换成一个用户。

```python
class LoginStrategy[RequestT: LoginRequestBase](Protocol):
    async def identify(self, request: RequestT) -> AuthenticatedUser: ...
```

客户端校验、租户校验、记最后登录、签发令牌在所有方式里一模一样，留在 `AuthService.login`。
RuoYi 的五个策略各自抄了一遍建 token 的六行，改令牌时长要改五处。

**加一种登录方式改四处，`AuthService` 不动：**

1. `constants.py` 的 `GrantType` 加一个成员；
2. `schemas.py` 加一个请求体变体，加进 `LoginRequest` 那个联合；
3. `strategies.py` 加一个类，实现 `identify`；
4. `dependencies.py` 的 `get_login_strategies` 加一行。

漏掉第 3、4 步，`tests/modules/auth/test_strategies.py` 会红 —— 它拿联合的成员和注册表的
键对比。RuoYi 靠"容器里有没有这个 bean"在运行时发现漏配，这里在提交前就发现。

还要记得**把新类型写进 `sys_client.grant_type`**：客户端那一列决定"这个端开通了什么"，
`GrantType` 决定"服务端做了什么"，两者都满足才登得进来。种子数据里的 PC 端是
`password,social`，所以它**默认用不了邮箱登录**，要先给那一行加上 `email`。

## 邮箱验证码登录

```
POST /auth/email/code   { "email": "alice@example.com" }
POST /auth/login        { "grantType": "email", "clientId": "…", "email": "…", "emailCode": "123456" }
```

对齐 RuoYi 的 `EmailAuthStrategy`，两处不同：

- **只给注册过的邮箱发码**，地址没注册时也回成功。RuoYi 不查，等于任何人都能拿它用我们的
  SMTP 往任意地址发信；如实回答"未注册"又等于开放一个不要凭据的邮箱枚举接口。
- **先验码，再查账号。** RuoYi 反过来（先 `loadUserByEmail` 再验码），那样随便填一个码就能
  试出这个邮箱注册没注册：查不到账号和码填错是两个不同的响应。

码的生成、有效期、重发冷却在 `modules/emailcode`，这一层只调 `verify`。

## 令牌怎么设计的

**随机串，不是 JWT。** 服务端存着才算数，所以登出、改密、封号删一个 key 就立刻生效；
JWT 签发出去收不回来，要撤销仍然得在服务端存一份黑名单，等于两套机制并存。代价是每次
请求多打一次 redis。

**redis 里存的是令牌的 sha256，不是令牌本身。** dump、慢查询日志、误开的监控面板都可能把
key 露出去，露出去的如果是原文，看到的人直接就登进来了。

**访问令牌的 key 按刷新令牌的时长过期，真正的过期时间写在值里。** key 跟着访问令牌一起
消失的话，"过期了"和"没这张令牌"在读的时候完全一样，而前端要按这两种分岔：

| 情况 | 业务码 | 前端行为 |
| --- | --- | --- |
| 令牌过期 | `9999` `TOKEN_EXPIRED` | 自动续签并重放这次请求 |
| 令牌不认识 / 已登出 | `8888` `LOGOUT` | 跳登录页 |
| 续签失败 | `8888` `LOGOUT` | 跳登录页 |

续签失败**必须**给 8888。给 9999 的话前端会拿它去续签，而失败的正是续签接口本身，
它自己触发自己，无限重试。

**刷新令牌一次性。** 用 `GETDEL` 取出即作废，续签时连旧的访问令牌一起删。被偷走的那张，
只要真正的用户先用掉，攻击者手上那张就废了。

## 业务规则在哪

编排在 `service.py` 和 `registration.py`，具体规则各回各家：

- **图形验证码** —— `CaptchaService.enabled` 为真时才校验，只在密码登录那条路上
  （`PasswordLogin`）。开关只有验证码模块一处读得到，各调用方自己去读配置的话，迟早有个
  入口悄悄不再校验。
- **邮箱验证码** —— `EmailCodeService.verify()`，只在 `EmailLogin` 那条路上。
- **客户端** —— `ClientService.ensure_grant_allowed()`。规则本体在 `Client` 实体上。
  客户端模块只知道这个端开通了什么，不知道服务端实现了什么，后者是 `GrantType` 和策略
  注册表的事。
- **租户可用性** —— `TenantService.ensure_usable()`；注册还要判人数上限，走
  `ensure_can_accept_new_user()`。规则本体在 `Tenant` 实体上。
- **账号密码、账号状态** —— `UserService.authenticate()`。密码哈希不出 user 模块，
  auth 拿到的是 `AuthenticatedUser`。
- **注册开关** —— `RegistrationService.register` 第一件事就是看 `REGISTER_ENABLED`，关着
  直接抛 `RegistrationDisabled`，不查库也不验验证码。
- **账号名唯一、密码哈希** —— `UserService.create()`。

账号名和密码的格式约束在 `constants.py` + `schemas.py`。注意**登录不套注册那套格式规则**，
只做一个防滥用的长度上限：存量账号（从 RuoYi 导过来的、管理员直接建的、规则改之前注册的）
不一定符合现在的规则，套上去就是让这批人登不进来。

## 登录日志

成功、失败、登出、注册各记一条到 `sys_logininfor`，落库在 `modules/logininfor`。

**这四个接口都不标 `@oper_log`**：操作日志那张表没有客户端、浏览器、操作系统、失败原因，
而登录时还没有身份可填进"操作人"，记进去只是同一件事写两张表。`POST /auth/email/code`
是例外，它标了——那条记的是"谁的邮箱被请求发码"，登录日志不覆盖。RuoYi 同理，
它的 `AuthController` 上一个 `@Log` 都没有。

RuoYi 把 `recordLogininfor` 撒在五个策略、`SysLoginService` 和 `SysRegisterService` 里，
一共八处，加一种登录方式就得记得再抄一遍。这里所有登录方式共用 `AuthService.login` 里的
一个 try/except：

```python
try:
    client = await self._clients.ensure_grant_allowed(...)
    await self._tenants.ensure_usable(...)
    user = await self._strategies[request.grant_type].identify(request)
except Exception as exc:
    await self._journal.record(..., status=LoginStatus.FAIL, message=failure_message(exc))
    raise
```

策略只管认人，记日志这件事它们一个字都不用写。

怎么拼记录、写失败了怎么办收在 `journal.py` 的 `LoginJournal`，登录和注册两条路共用它。
`logininfor` 模块本身不吞异常（写不进去要让调用方知道），"旁路失败不能影响主流程"这个决定
是认证侧做的，所以放在这里，而且只有一处。

**失败那条的文案取自异常映射表**（`failure_message`），管理员在登录日志里看到的和用户当时
看到的是同一句，对得上才好排查。没登记过的异常（也就是 bug）只记一句通用的"登录失败"：
原始异常信息可能带着内网地址和 SQL，那些进应用日志，不进业务表。

**失败时记的是用户填的那个串**（`request.identity`：密码登录是账号名，邮箱登录是邮箱），
成功时记库里的账号名 —— 失败时根本没有账号可查，而那正是这张表要留下的东西。

写日志失败只 `logger.exception`，不影响这次登录的结果。

## 连错锁定

对应 RuoYi 的 `SysLoginService.checkLogin()`：redis 里按身份计数，连错 `AUTH_MAX_RETRY_COUNT`
次锁 `AUTH_LOCK_MINUTES` 分钟，锁定期内直接拒，凭据对不对都不看。实现在 `lockout.py`。

**只有"校验凭据"那一步失败才计数**，由各个策略用 `guard()` 圈出来：

```python
async with self._lockout.guard(request.tenant_id, request.username):
    return await self._users.authenticate(...)
```

圈的范围是关键。图形验证码错**不算**一次输错 —— 不知道密码的人也能触发它，算进去就等于给了
任何人一个锁死别人账号的开关。邮箱登录圈的是验码那一步，不是查账号：查不到账号说明这个邮箱
没注册，那不是"输错了"。

和 RuoYi 的三处不同：

- **key 带租户**（`auth:login-fail:<租户>:<身份>`）。RuoYi 只用账号名，多租户下两个租户的
  同名账号共用一个计数器。
- **锁上时是 429**，不是 401：凭据对不对已经不重要了，等一会儿再来就行。RuoYi 用的是它自己
  那套业务异常，HTTP 上分不出来。

### 用户看到什么

```
第 1 次  401  账号或密码错误，还可以再试 4 次
…
第 4 次  401  账号或密码错误，还可以再试 1 次
第 5 次  429  登录失败次数过多，请 10 分钟后再试
```

**次数和等待时长都告诉用户。** 少给爆破脚本一点信息听起来划算，但那点信息它一次探测就拿到了
（试到锁为止，阈值是全局配置、对所有账号都一样），而代价是真人用户毫无预警地被锁十分钟 ——
他根本不知道系统有锁这回事，只会以为服务坏了，然后继续重试，把 TTL 一次次续下去。

带数字的文案由异常的 `public_message` 提供（`app/core/exceptions.py` 的 `public_message_for`），
映射表里那句固定文案是兜底。写进去的必须是我们自己拼的句子，**不能是 `str(exc)`** —— 原始
异常带着内网地址、SQL 和账号名，那正是这张表默认只给固定文案的原因。

**只改文案，不换异常**：状态码和业务码还是各模块自己那一份（密码错还是 401，邮箱验证码错还是
400），前端的分支不受影响。登录日志记的也是这一句，管理员看到的和用户看到的完全一样。

计数每次失败都重设 TTL，所以是"最后一次错误之后安静满 lockTime"才解锁；登录成功立刻清零，
否则一个每天输错一两次的人迟早被自己锁住。

## 校验顺序

登录：客户端 → 租户 → （这种方式自己的凭据）→ 记最后登录 → 发令牌。

前两道对所有登录方式都一样，所以在最前面：一个没登记或者被停掉的端，不该拿登录接口去试哪些
租户存在。凭据放最后，前面任何一步失败都不该泄漏"这个账号存不存在"。

各方式内部：

- 密码登录 —— 图形验证码 → 账号密码。验证码便宜，又正是用来挡批量试密码的。
- 邮箱登录 —— 邮箱验证码 → 查账号。

**图形验证码从"最前面"挪到了密码登录内部**，这是接邮箱登录时改的。原来的理由是"它最便宜，
放在查库之前"，现在它只是密码登录这一种方式的挑战，让 `AuthService` 替某一种方式验它，就得
在编排里写一个"这是不是密码登录"的判断。代价是一次填错验证码的请求多两次主键点查；真正的
防撞库要靠限流，不是靠这两条查询的顺序。

字段格式（含 `grantType` 的取值、每种方式各要哪些字段）在这一串之前，由 schema 拦。

注册：开关 → 验证码 → 租户 → 账号名唯一 → 落库。

## 已知缺口

- **`getUserInfo` 的 `roles` / `buttons` 恒为空。** `sys_role`、`sys_menu` 还没建，接了角色
  模块之后从那边取。字段现在就在，因为前端无条件读它们。
- **续签不重查客户端。** 会话里存了 `client_id` / `client_key` / `device_type`，续签时原样
  带过去，不回头看这个端是不是被停用了（租户和账号都重查了）。停用一个端最长会多撑一个
  刷新令牌的有效期。
- **令牌有效期不按端配。** `sys_client` 上的 `active_timeout` / `timeout` 两列没人读，签发用
  的是全局配置。
- **`client_secret` 从来没被校验过。** 登录只认 `client_id`，任何人拿到它就能当那个端。
- **停用账号不会立刻踢下线。** 会话躺在 redis 里不会自己失效，最多再撑一个访问令牌的
  有效期（默认 30 分钟），续签时重新查库才拦得住。要立刻生效得再存一份
  `user_id -> 令牌摘要` 的索引，按 user_id 反查会话并删掉。
- **不设当前租户上下文。** `infra/db/tenant.py` 的 ContextVar 没有在请求里设过，要按租户
  过滤的查询自己从 `CurrentUserDep` 拿 `tenant_id` 传进去。
- **锁账号只按身份计数，不按 IP。** 换 IP 太容易，按 IP 数等于没数；代价是知道别人账号名
  的人可以把它锁掉（`AUTH_MAX_RETRY_COUNT` 别配太小）。要两者都防得上限流设施。
- **没有限流，也不锁账号。** 登录接口目前只有验证码挡着，密码可以无限试。接了限流设施要
  在这个接口和 `POST /auth/email/code` 上加。
- **邮箱登录的地址不作为账号唯一键。** `sys_user.email` 上没有唯一约束（RuoYi 的表结构就
  没有），同一租户下两行填了同一个邮箱时，登进哪个账号不确定。要收紧得先处理存量重复数据。
- **注册不收邮箱**，所以自助注册出来的账号用不了邮箱登录，得管理员或导入脚本把 `email`
  这一列填上。
- **发码接口是同步发信的**，注册过的地址要等 SMTP 投递、没注册的立刻返回，掐表能把两者
  分开。细节见 `modules/emailcode` 的缺口那一节。
- **单点登录没做。** 同一个账号可以同时登很多处，互不影响。要"顶号"同样得先有上面那份索引。
- **没有第三方登录、短信登录、租户下拉框**（RuoYi 的 `/auth/tenant/list`）。短信登录按上面
  "加一种登录方式"那四步走，`SmsLogin` 需要一个和 `emailcode` 对称的短信码模块。
- **注册开关是全局的**，RuoYi 放在 `sys_config` 里可以按租户配。配置模块落地后再细化。
- **注册不发令牌**，也不给新账号分配角色和部门。
- **人数上限在并发下会超一两个**：两个请求拿到同一个当前人数一起通过。要严格卡住得锁租户行。
- **只有登录加密了请求体，注册没有。** `/auth/login` 标了 `@api_encrypt()`，路由用同时继承
  `CryptoRoute` 和 `OperLogRoute` 的 `SecureRoute`（先解密再采集日志）。注册也传密码，要开的
  话在端点上加一行 `@api_encrypt()` 就够了，测试里用 `tests/encrypted_client.py` 的
  `post_encrypted` 发请求。
  代价是 `API_CRYPTO_PRIVATE_KEY` 成了每个环境的必填项，缺了应用直接起不来。
