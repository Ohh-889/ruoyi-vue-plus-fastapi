# auth

认证上下文。对应 RuoYi 的 `AuthController` + `SysLoginService` + `SysRegisterService`。

已经做完：账号密码登录、邮箱验证码登录、手机验证码登录、登出、令牌续签、注册、
多端登录和在线设备管理、登录页的租户下拉框。第三方登录还没有。

## 对外入口

| 接口 | 说明 |
| --- | --- |
| `GET /auth/tenant/list` | 登录页的租户下拉框，不用带令牌。带了令牌且是超管则不按域名筛 |
| `POST /auth/login` | 登录，按 `grantType` 分派，返回 `token` + `refreshToken` |
| `POST /auth/email/code` | 给邮箱发登录验证码 |
| `POST /auth/sms/code` | 给手机号发登录验证码 |
| `POST /auth/logout` | 退出登录，两张令牌一起作废。令牌过期或没带也回成功 |
| `POST /auth/refreshToken` | 拿刷新令牌换一对新的 |
| `GET /auth/online` | 我的在线设备，最近登录的在前，`isCurrent` 标出本机 |
| `DELETE /auth/online/others` | 下线除本机外的所有设备，返回下线了几台 |
| `DELETE /auth/online/{token_id}` | 下线指定设备，`token_id` 取自在线列表 |
| `GET /auth/online/all` | 本租户全部在线会话，分页，可按 `ipaddr` / `userName` 筛，**要超管** |
| `DELETE /auth/online/all/{token_id}` | 强退全站列表上的某一台设备，**要超管** |
| `GET /auth/online/user/{user_id}` | 某个账号的在线设备，**要超管** |
| `DELETE /auth/online/user/{user_id}` | 强退某个账号，返回下线了几台，**要超管** |
| `DELETE /auth/lockout/{identity}` | 解锁连错锁住的账号，返回原来锁没锁着，**要超管** |
| `POST /auth/register` | 自助注册，成功返回新账号的 `user_id` 和 `username` |

模块内的用例入口有三个：

| 入口 | 管什么 |
| --- | --- |
| `service.py` 的 `AuthService` | 登录、登出、续签、解析令牌 |
| `online/` 的 `OnlineService` | 在线会话的查询和强退 |
| `registration.py` 的 `RegistrationService` | 自助注册 |

分开是因为三边改动的理由不一样。注册和登录的交集只有"都往登录日志里记一笔"，合在一起时
`AuthService` 要同时握着验证码服务和令牌仓储，而其中任何一个都只有一半方法用得上；在线会话
那几个用例只用得上令牌仓储一个依赖，改它们的理由是管理端那张表格，不是认证规则。

三者不互相调用。登录挤设备、登出销毁会话和强退动的是同一批 key，那是 `repository.py` 的事。

发邮箱和手机验证码不在这三个里，它们是 `strategies/email.py` 的 `EmailLogin.send_code()` 和
`strategies/sms.py` 的 `SmsLogin.send_code()` —— 挑战由谁发出、由谁判对错是同一个决定，
拆开写迟早配出两套规则。

"当前登录用户"也不在这里，是 user 模块的 `GET /system/user/getInfo`：那份响应体要带角色和
菜单按钮，数据在 user / role / menu 那边，放 auth 会把三个模块反向拖进来。

图形验证码在 `modules/captcha`，`GET /auth/code` 由那个模块提供；邮箱验证码的生成和投递在
`modules/emailcode`，手机验证码在 `modules/smscode`。它们共用 `/auth` 前缀。

**别的模块要"当前登录的是谁"，声明 `dependencies.py` 的 `CurrentUserDep`**，拿到的是
`AuthSession`（`user_id` / `tenant_id` / `username` / `nickname`）。它和 `service.py` 一样是
本模块的对外入口，其余文件不要 import。

```python
from app.modules.auth.dependencies import CurrentUserDep


@router.post("/orders")
async def create_order(body: CreateOrderRequest, me: CurrentUserDep) -> R[OrderResponse]: ...
```

匿名也能调、但登录之后多给一点内容的接口用 `OptionalUserDep`（匿名和令牌不认都给 `None`）
和 `SuperAdminFlagDep`（是不是超管，只回真假，不挡人）。租户下拉框是目前唯一的用例。
需要身份的接口不要用它们，那会把"令牌过期"悄悄变成"当匿名处理"。

## 解析令牌顺手做的三件事

`_enter_data_scope` 在确定"这次请求是谁"之后，把身份放进三个 ContextVar：租户（查询自动补
条件）、操作者（写入自动填审计列）、脱敏判定函数（响应按权限出明文还是掩码）。所以**需要
登录的接口必须挂 `CurrentUserDep`**，漏挂的三个后果分别是看得见所有租户、审计列留空、
以及所有脱敏字段一律掩码。

脱敏那一个的判定规则见根 `README.md` 的"响应字段脱敏"，两处和 `require_perm` 故意不一样的
地方写在 `_sensitive_guard` 的 docstring 上。

回自己数据的接口挂 `allow_self_view()`，整个响应给明文：

```python
router = APIRouter(prefix="/system/user/profile", dependencies=[allow_self_view()])
```

**挂之前确认这个接口一条别人的数据都不会回**，它不区分响应里的哪一行属于谁。

## 租户下拉框为什么在这里

`GET /auth/tenant/list` 的路由在 auth，**挑哪几家的规则在 tenant 模块**
（`TenantService.list_choices`）。这里只从请求里取两个事实传过去：打在哪个域名上
（`get_request_host`，先看 Referer 再退回 Host，理由见那个函数），调用方是不是超管。

规则拆在三个模块里："能选哪几家"归 tenant，"这次请求是谁"归 auth，"他是不是超管"归 user。
接口层一个业务 `if` 都没有。

## 目录：哪些文件会因为发 v2 而多出一份

```
dependencies.py        装配。不随版本变
api/
└── v1/
    ├── routes/        路由。登录那一组和在线会话那一组各一个文件
    └── schemas/       对外契约
credentials/           登录凭据，用例的入参。一种方式一个模块
registration.py        注册用例 + 它的入参和出参
online/                在线会话的用例 + 它的筛选条件和结果
service.py             登录、登出、续签、解析令牌
repository.py          令牌在 redis 里怎么存
strategies/            每种登录方式怎么认人
session/               令牌、设备、会话记录
```

包再往下一个类一个文件，文件名是类名的蛇形写法；`__init__.py` 只做 re-export，包外从它
import，不要点到子模块。

判据是"这个文件会不会因为发 v2 而出现第二份"。会的进 `v1/`，不会的留在外面。装配的是
service 和 repository，和契约版本无关，所以它不在 `api/v1/` 里。

装配整个摆在模块根的 `dependencies.py`，本模块没有 `api/deps.py`：十六个模块的路由要挂
`CurrentUserDep` / `SuperAdminDep` / `require_perm`，而跨模块 import 对方的 `api/` 由 CI 拦着。
本文件里也没有任何只有 api 层用得着的东西。

**`api/v1/schemas/` 里的类型不出这个包。** 用例收发的是 `credentials/` / `registration.py` /
`online/` 里的内部类型，两边靠请求体上的 `to_*()` 和响应体上的 `from_*()` 接起来：

```python
tokens = await service.login(body.to_credentials(), caller=caller)
return R.ok(LoginTokenResponse.from_tokens(tokens), msg="登录成功")
```

让 `AuthService.login` 直接收 `LoginRequest`、直接返回 `LoginTokenResponse` 会短几行，代价是
整条登录流程长在 v1 的契约上：v2 一来，要么两个版本各走一遍完整的登录，要么 v2 被迫沿用
v1 的字段名。策略层同理，`identify` 收的是凭据不是请求体，改一次别名不该动到每一种登录方式。

内部类型的字段名因此也不必跟着契约。图形验证码那两个对外叫 `uuid` / `code`（沿用 RuoYi，
对已经在用的调用方是既成事实），进了 `PasswordCredentials` 就是 `captcha_id` / `captcha_answer`。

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

**分派用请求体的可辨识联合**（`api/v1/schemas/login_request.py`）：

```python
LoginRequest = Annotated[
    PasswordLoginRequest | EmailLoginRequest,
    Field(discriminator="grant_type"),
]
```

每种方式各自声明自己的必填字段，`grantType` 不认识直接 422，报错里还会把认得的 tag 列出来。
比 RuoYi 那句 `containsBean` 早一步：不用进用例就挡下了，而且 OpenAPI 会渲染成带
`discriminator` 的 `oneOf`，Swagger 上能按类型切换表单。

**认人用策略注册表**（`strategies/` + `dependencies.py` 的 `get_login_strategies`）。策略
只负责**各方式真正不同的那一步**：验它自己的挑战、把凭据换成一个用户。一种方式一个模块
（`strategies/password.py`、`strategies/email.py`），共同的形状在 `strategies/base.py`。

```python
class LoginStrategy[CredentialsT: LoginCredentials](Protocol):
    async def identify(self, credentials: CredentialsT) -> AuthenticatedUser: ...
```

客户端校验、租户校验、记最后登录、签发令牌在所有方式里一模一样，留在 `AuthService.login`。
RuoYi 的五个策略各自抄了一遍建 token 的六行，改令牌时长要改五处。

**加一种登录方式改五处，`AuthService` 不动：**

1. `constants.py` 的 `GrantType` 加一个成员；
2. `credentials/` 加一个模块，写一个凭据类，`grant_type` 指向那个成员，在 `__init__.py` 导出；
3. `api/v1/schemas/` 加一个请求体变体文件，写它的 `to_credentials()`，加进 `login_request.py`
   那个联合，并在同文件的 `_EXAMPLES` 里加一条示例；
4. `strategies/` 下加一个模块，写一个实现 `identify` 的类，在 `__init__.py` 导出；
5. `dependencies.py` 的 `get_login_strategies` 加一行。

漏掉第 2、4、5 步和第 3 步的示例，`tests/modules/auth/test_strategies.py` 会红 —— 它拿联合
的成员、`to_credentials()` 产出的 `grant_type`、注册表的键和示例的键四方对比。RuoYi 靠"容器
里有没有这个 bean"在运行时发现漏配，这里在提交前就发现。

那组示例是给 Swagger 用的：它对请求体的 `oneOf` 不给变体切换，Example Value 只按联合的第一个
成员生成，挂上具名示例才会出下拉框。Redoc（`/redoc`）读 `oneOf` 本来就正常，三种方式各是什么
字段在那边看得更全。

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

## 手机验证码登录

```
POST /auth/sms/code   { "phone": "13800138000" }
POST /auth/login      { "grantType": "sms", "clientId": "…", "phone": "…", "smsCode": "123456" }
```

规则和邮箱那条逐条一样：只给注册过的号码发、号码没注册也回成功、先验码再查账号。码的
生成和冷却在 `modules/smscode`。

**没有短信服务商也跑得通。** 默认的 `SMS_PROVIDER=log` 把验证码写进服务端 warning 日志
而不是真发出去，整条登录路径是真的。生产环境必须换成真实服务商，否则谁能读日志谁就能登录
任何账号，接法见 `app/infra/sms/__init__.py`。

手机号登录要求账号的 `sys_user.phonenumber` 有值，种子数据里的账号默认没填，本地试要先
更新一行。`sys_client` 那边不用管：PC 端的 `grant_type` 由迁移 `b7e41c9a2f08` 补上了
`sms` 和 `email`，app 端建库时就带着 `sms`。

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

**取出刷新令牌之后任何一步失败，整条会话作废**（`AuthService.refresh` 那段 except）。两张
令牌已经没了，只把设备记录和两份在线索引留着的话，列表里会多出一台点不动的设备，挂到刷新
令牌到期才消失——账号被停用时尤其明显，人已经登不上了，管理端还显示他在线。

## 会话时长按端配

一条会话闲置多久算下线、最长能活多久，由**签发它的那个端**决定，读的是 `sys_client` 上的
两列（对应 sa-token 的 `activeTimeout` / `timeout`）：

| 列 | 管什么 | 种子值 | 全局兜底 |
| --- | --- | --- | --- |
| `active_timeout` | 闲置超时 | 1800（30 分钟） | `AUTH_IDLE_TIMEOUT_MINUTES` |
| `timeout` | 整条会话的寿命，也就是刷新令牌的时长 | 604800（7 天） | `AUTH_REFRESH_TOKEN_EXPIRE_DAYS` |

**访问令牌的时长不在这里，仍然是全局的**（`AUTH_ACCESS_TOKEN_EXPIRE_MINUTES`）：sa-token 没有
access / refresh 之分，`sys_client` 上没有对应的列。`active_timeout` 的种子值正好也是 30 分钟，
那是巧合，不是对应关系。

唯一的例外是访问令牌不能比整条会话还长命：`timeout` 配得比它还短时，访问令牌跟着缩到一样短
（`AuthService._issue` 里那个 `min`）。不缩的话，装着会话的 key 会先于 `expires_at` 消失，而
"过期"和"不认识"在前端是相反的两条路；报出去的 `expiresIn` 也会是一个会话活不到的数字。

**两列的 `-1` / `0` 都表示不限**，解读在客户端模块（`Client.idle_timeout` / `session_ttl`），
这边收到的是 `timedelta | None`。`timeout` 不限时，那六个 key 一个期限都不带——**它们不再自己
回收**，只能靠登出、踢人和闲置超时清掉；登录响应里的 `refreshExpiresIn` 这时报 `-1`。

### 全局配置退成了兜底

那两个环境变量现在**只在拿不到端的时候才生效**。`sys_client` 上两列是 NOT NULL 带默认值的，
每一行都有值，所以正常路径上走不到它们——**要改闲置超时或会话寿命，改的是客户端那一行，不是
环境变量**。真正会用到兜底的只有一种：加这几个字段之前签发的老会话，它们的记录里没有这两个值。

代价要认：种子数据里 `active_timeout` 是 1800，所以**闲置超时从此默认是开着的**（30 分钟），
而在这之前 `AUTH_IDLE_TIMEOUT_MINUTES` 默认 0、一条都不判。这也正是 RuoYi 的既有行为。不想要
就把那一行改成 `-1`。

### 时长跟着会话走，不回头查库

两个值在登录那一刻定下来，写进 `AuthSession` / `RefreshRecord` / `DeviceSession`（编解码在
`session/durations.py`）。**续签沿用登录时的那一份，不重查 `sys_client`**：续签请求里没有
clientId，而且改那两列只该对之后的新登录生效。读在线列表时判闲置同理——回头查库等于一张十行
的列表查十次。

记录里存的是秒数，**`0`（不限）和 `None`（老记录，按全局配置算）必须分得开**。混成一个之后，
一个配了"永不闲置超时"的端会被全局阈值管上，而这件事在在线列表上看不出来：那些会话只是悄悄地
少了几台。`AuthorizedClient` 上那两个字段因此也没有默认值——`None` 在那儿的意思是"配的就是
不限"，给了默认值，"忘了填"和"配了不限"就长得一模一样了。

### 闲置超时不再受 AUTH_TRACK_LAST_SEEN 摆布

这条会话有闲置超时时，**即使关掉 `AUTH_TRACK_LAST_SEEN` 也照写活跃时间**：那是判定的唯一依据，
不写等于 `active_timeout` 配了个永远不生效的值。全局那一份靠 `Settings` 的 validator 在启动时
挡住同样的配错（见下面"闲置超时"），按端配的挡不住——值在库里，起服务的时候还没人读它。

所以那个开关现在的含义窄了一点：它管的是"在线列表要不要显示最近活跃时间"。按请求量计费这件事
照旧，只是现在也可能由某个端的 `active_timeout` 触发。

### 各端时长不同时，在线索引只延长不缩短

两份在线索引是一个账号所有设备共用的一个 key。一次一小时的登录如果把整份索引的 TTL 拉到一小时，
那些还能活七天的设备就跟着从在线列表里消失了——设备 key 还在，人还登着，列表上却看不见也踢不掉。
`_ISSUE_LUA` 里那个 `keep` 因此只把期限往长了改，读期限还必须在 `ZADD` 之前：ZADD 建出来的新
key 本来就没有期限，读晚了和"配了永不过期"分不开。

## 多端登录和秒踢

同一个账号可以同时登很多台，每次登录是一台独立的设备，互不覆盖。用户能列出自己的在线设备，
把其中任意一台（包括本机）立刻下线。

### sid：设备的身份

令牌每次续签都换，所以它当不了"这是我手机上那次登录"的标识。`sid` 是另一个随机串，登录时
生成，**续签时沿用不变**，在线列表里每一行认的就是它。对外叫 `tokenId`，跟着 RuoYi
`SysUserOnline` 的字段名——但它不是令牌，拿到别人的 sid 也登不进来。

### 一次登录写五个 key

```
auth:token:<访问令牌摘要>       这张令牌背后的会话
auth:refresh:<刷新令牌摘要>     配套的刷新记录
auth:device:<sid>               这台设备当前拿着哪两张令牌，外加 IP、归属地、浏览器
auth:online:user:<租户>:<用户>  该用户所有 sid，score 是登录时间
auth:online:tenant:<租户>       该租户所有 sid，给管理端的全站列表
auth:seen:<sid>                 最近活跃时间，只在开了 AUTH_TRACK_LAST_SEEN 时才更新，
                                同时是闲置超时的判定依据
```

中间三个是为多端准备的。**踢人时由 sid 反查出那两张令牌摘要直接删掉**，所以普通请求的开销
一点没变：还是一次 `GET`，查不到就是 401。

**只在登录成功之后写。** 失败的登录只往 `sys_logininfor` 记一条 `FAIL`，redis 里一个 key
都不留——签发是编排里最后一步，前面任何一道校验没过都走不到。

两份索引各有各的用处，都得维护：按用户的那份撑起"我的在线设备"和设备上限，按租户的那份
撑起管理端的全站列表。合成一份不行——全站列表要么得扫 key，要么得先拿到全租户的用户 id。
所以下线一台设备时**两份都要摘**，漏掉租户那份，被踢的会话会一直挂在管理端列表上。

这一条是选不透明令牌换来的。JWT 那条路上访问令牌本身撤不掉，只能让每个请求都去查一次
"这台还在吗"，等于把省下来的那次 redis 又付回去，还多一套黑名单要维护。

### 三个必须一起看的细节

**踢人不留墓碑。** 被踢的人应该跳登录页（`8888`）。留了 `rotated` 墓碑他会拿到 `9999`，
前端跑去续签，而续签同样被拒，绕一圈才回到登录页。

**续签要过设备这一关。** 被踢的那台手里还有一张没用过的刷新令牌，不拦住它，秒踢就被续签
绕过去了——旧令牌确实没了，但续签又签出一对新的挂回来。踢人已经把刷新令牌一起删了，所以
常见路径上报的是"刷新令牌不存在"；`DeviceKicked` 留给"踢人正好落在续签中间"那一种。

**"设备还在吗"和"写新令牌"是一步。** 分成两条命令的话，中间那道缝里的踢人会白踢。仓储用
一段 Lua 把这两件事焊在一起（`repository.py` 的 `_ISSUE_LUA`），登录和续签走同一段脚本，
区别只是登录不要求设备已存在。

**踢人要核对设备属于谁。** sid 从请求里来，在线索引限定在调用方名下，但 `auth:device:<sid>`
是全局的——不核对就等于任何人拿到别人的 sid 都能把别人踢下线。

### 谁该让位：数量上限和同端互斥

两条规则各自一个开关，都在登录**签发之后**跑（刚登录的这台最新，它必须留下），共用一次
在线列表查询，实现在 `AuthService._make_room`。

**只挤比自己旧的那些。** 同一个账号两次登录几乎同时完成时，两边读到的列表里都有对方，光凭
"不是我自己"来筛，同端互斥会让两台互相挤掉，两个人都是刚登录就掉线。按登录时间比（同一刻
的两次靠 sid 分先后），最新的那次一定留得下来，不需要加锁。

| 配置 | 默认 | 规则 |
| --- | --- | --- |
| `AUTH_MAX_DEVICES` | `0`（不限） | 超过几台就把最早登录的挤下线。配 `1` 就是"顶号" |
| `AUTH_EXCLUSIVE_DEVICE_TYPE` | `false` | 同一种 `device_type` 上只留最新那次登录，手机和电脑并存 |

这两条挤的是"同一个人又登了一次"，闲置超时（下面那一节）清的是"登了之后再没来过"。同一台
电脑重新登录后旧会话还挂在列表上，两条路都能解决：`AUTH_EXCLUSIVE_DEVICE_TYPE` 当场顶掉，
`AUTH_IDLE_TIMEOUT_MINUTES` 等它闲置到点。

两个默认都不生效。开着 `AUTH_EXCLUSIVE_DEVICE_TYPE` 的话，用户开第二个浏览器窗口就会把第
一个顶下线——多数后台系统不希望这样，所以它得由使用者显式打开。

同端互斥按 `sys_client.device_type` 分组，这次登录没带客户端（`device_type` 为空）时不判：
无从知道它算哪一类端，宁可不踢。

### 在线列表上的三列

**IP 归属地**（`loginLocation`）在登录时解析一次存进设备记录。走 `app/infra/ipregion.py`，
和登录日志同一个实现：不装地址库时内网地址仍然认得出来，公网地址是"未知"。每次展示都现查
的话，一张十行的列表就是十次地址库查询，而这个值在一台设备的一生里不会变。

**浏览器和操作系统**同理，登录时由 `app/core/useragent.py` 解析一次。

**最近活跃时间**（`lastSeenTime`）不一样，它必须跟着请求走：开了 `AUTH_TRACK_LAST_SEEN`
之后，**每个通过鉴权的请求都会多写一次 redis**。这是整套会话机制里唯一按请求量计费的地方
（踢人、列表都只在写和查的时候花钱），不看这一列就关掉它。

写的时候用 `SET ... XX`，只改已经存在的 key。写不存在的 key 会给刚被踢掉的设备留下一条活跃
记录——myadmin 那版把活跃时间写进会话本身，正是靠一段 Lua 才挡住这种"盲写复活"。这里把它
单独放一个 key，从根上没有这个问题：设备记录才是判在不在线的依据。

### 闲置超时

超过这个时长没发过请求的会话当场作废，用户重新登录。对应 sa-token 的 `activeTimeout`，
RuoYi 的在线列表靠它滤掉那些"没登出但早就不动了"的会话。

**阈值按端配**，来自 `sys_client.active_timeout`（种子值 30 分钟），见上面"会话时长按端配"。
`AUTH_IDLE_TIMEOUT_MINUTES` 退成了兜底值，只对加那几个字段之前签发的老会话生效。下面这一节
讲的是判定本身，两条路的规则完全一样，区别只是阈值从哪儿来。

它治的是一类前端没法兜住的情况：**用户直接关掉浏览器走人**，前端根本没有机会调登出，那条
会话就挂在在线列表里到刷新令牌过期为止，手里那张刷新令牌也一直有效。前端在跳登录页之前调
一次 `/auth/logout` 能解决大半（访问令牌过期了照样调得通，`take` 认的是摘要，key 的 TTL 跟
着刷新令牌走），但它只覆盖得到前端还活着的那些情况。

判定统一在仓储层（`TokenRepository._is_idle`），因为三条路都会碰到闲置会话，阈值散到用例里
迟早配出两套规则：

| 路 | 什么时候判 | 结果 |
| --- | --- | --- |
| 校验访问令牌 | `keep_alive` 刷新活跃时间时顺手 | `SessionIdle`，8888 跳登录页 |
| 续签 | 签发之前 | `SessionIdle` |
| 读在线列表 | `_read_index` 读出设备之后 | 从列表里消失 |

**续签那条不能漏。** 关掉页面放一夜的人回来时访问令牌早过期了，前端第一个动作就是拿刷新
令牌续签；只拦校验那条路，闲置超时形同虚设。判定要在签发之前 —— 续签本身会把活跃时间刷成
此刻。

**闲置的会话是当场作废，不是从列表里藏起来。** 只滤不删的话，列表说他下线了，他手里的刷新
令牌却还能换出一对新的。

判定依据是 `auth:seen:<sid>`，所以 `AUTH_IDLE_TIMEOUT_MINUTES > 0` 必须同时开
`AUTH_TRACK_LAST_SEEN`，两者配不齐时**启动直接报错**（`Settings` 里那个 validator）：静默
不生效的话，部署方以为闲置会话会被清掉，实际上一条都不会掉线，而且不看在线列表发现不了。
代价也要认：闲置超时不是免费的，它要求那个按请求量计费的开关一直开着。

按端配的那一份挡不住——值在库里，起服务的时候还没人读它。所以那条路改成了**只要这条会话有
闲置超时就照写活跃时间**，不看 `AUTH_TRACK_LAST_SEEN`（`AuthService.resolve`）。同一个决定，
一个在启动时报错，一个在运行时自己保证。

`keep_alive` 用 `SET ... XX GET` 一条命令拿旧值再写新值。判定要的正是"这次之前多久没动过"，
分成 GET + SET 两条的话每个请求都要多跑一次往返。

**活跃的判定基准是"有没有请求打到后端"，不是"人在不在用"。** 两个方向都要认：用户盯着一个
长页面读半小时不点任何东西，后端看到的是闲置；反过来，页面上有个定时轮询、或者开着
WebSocket / SSE（复核间隔默认 60 秒，走的是 `AuthService.resolve`，会刷新活跃时间），人离开
一整夜会话也不会闲置。**开了长连接的部署等于关掉了闲置超时**，要么别开这个开关，要么让长
连接的复核绕开活跃时间。sa-token 的 `activeTimeout` 同样是按请求算的。

### 续签不改设备的描述信息

登录时间、IP、归属地、浏览器说的是"这次登录"，续签时从旧设备记录里原样带过去。跟着续签走
的话，在线列表里每台设备都显示"刚刚登录"，这张表也就没用了。活跃时间是例外，续签本身就是
一次活跃。

### 管理端的在线列表

`GET /auth/online/all` 读 `auth:online:tenant:<租户>`，一次拿全量再在内存里筛和分页。不按
ZSET 下标分页：脏 sid 是读到设备为空时才发现的，只读一页的话每页都可能少几条，总数也对
不上。规模上限因此是"一个租户同时在线的会话数"，几千条没问题，十万级要换成按状态落库。

分页和筛选长在同一个 `OnlineQuery` 上，不能拆成几个参数——FastAPI（0.140）只要看到端点还有
别的查询参数，就会把查询模型当成一个名叫 `query` 的普通参数，然后报"缺少 query"。用例收的
是它翻出来的 `DeviceFilter`（`online/`）加一个 `PageWindow`，返回
`PageResult[OnlineDevice]`，接口层再拼成 `R[Page[UserOnline]]`。

对照 RuoYi 的同一张列表（`SysUserOnlineController.list`）：

| | RuoYi | 这里 |
| --- | --- | --- |
| 怎么找到在线会话 | `KEYS online_tokens:*` | `ZREVRANGE auth:online:tenant:<租户>` |
| 读 N 条 | 循环 `getCacheObject`，N 次往返 | 两次 `MGET` |
| 分页 | 不分页，全量返回 | `R[Page[UserOnline]]` |
| `tokenId` 是什么 | **token 明文**，看得到列表就拿得到所有人的登录态 | sid，只能用来踢人 |
| 闲置的会话 | 按 sa-token 的 `activeTimeout` 滤掉，只滤不删 | 按 `sys_client.active_timeout` 当场作废 |

`KEYS` 那条最要命：它遍历整个 keyspace 并阻塞 redis 单线程，在线用户一多，整个服务跟着卡。

### 管理端强退

`AuthService.kick_user(tenant_id, user_id)` 把一个账号的全部设备下线。管理员强退、停用账号、
重置密码后清场都调它——**用户模块以后加"停用账号"时调一次，停用就是立刻生效的**，不用等一个
访问令牌的有效期。

用例本身不判调用方有没有资格，那是接口上那道依赖的事。目前挂的是 `SuperAdminDep`：

```python
@router.delete("/online/user/{user_id}", response_model=R[int])
async def kick_user(user_id: int, admin: SuperAdminDep, service: AuthServiceDep) -> R[int]: ...
```

**这道门是角色模块落地前的过渡措施**，只认 `id == 1`（判定在 `UserService.ensure_super_admin`，
那个事实归用户模块）。它表达不了"运维角色也能强退"，粗，但不会放错人。角色模块接上之后换掉
这一个依赖就行，端点一行不用动。

租户不从请求里取，取的是调用者自己会话上的 `tenant_id`：让管理员传 `tenant_id` 等于给了他一个
跨租户强退的入口。

`AuthService.kick_session(tenant_id, sid)` 踢单台，对应 RuoYi 的 `forceLogout`：全站列表上点一行
就下线那一台，不牵连这个账号的其它设备。用户 id 从设备记录里读，调用方手里只有一个 sid。租户
照样核，理由同上。

它挂在 `/online/all/{token_id}` 而不是复用 `/online/{token_id}`：后者是用户下线自己的设备，只认
自己名下的 sid，两条路的权限和范围都不一样。合成一条的话，那道 `revoke` 里"设备属于谁"的核对
就得按调用方是不是管理员分岔，普通用户踢别人的门也跟着开在同一个端点上。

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
- **账号密码** —— `UserService.verify_credentials()`，返回用户 id。密码哈希不出 user 模块。
- **账号状态** —— `UserService.get_active()`，密码验过之后单独走一步。合成一步的话停用会落进
  连错锁定的计数里，见下面"连错锁定"。auth 拿到的是 `AuthenticatedUser`。
- **注册开关** —— `RegistrationService.register` 第一件事就是看 `REGISTER_ENABLED`，关着
  直接抛 `RegistrationDisabled`，不查库也不验验证码。
- **账号名唯一、密码哈希** —— `UserService.register()`。

账号名和密码的格式约束在 `constants.py` + `api/v1/schemas/`。注意**登录不套注册那套格式规则**，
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
    user = await self._strategies[credentials.grant_type].identify(credentials)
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

**失败时记的是用户填的那个串**（`credentials.identity`：密码登录是账号名，邮箱登录是邮箱），
成功时记库里的账号名 —— 失败时根本没有账号可查，而那正是这张表要留下的东西。

写日志失败只 `logger.exception`，不影响这次登录的结果。

## 连错锁定

对应 RuoYi 的 `SysLoginService.checkLogin()`：redis 里按身份计数，连错 `AUTH_MAX_RETRY_COUNT`
次锁 `AUTH_LOCK_MINUTES` 分钟，锁定期内直接拒，凭据对不对都不看。实现在 `lockout.py`。

**只有"校验凭据"那一步失败才计数**，由各个策略用 `guard()` 圈出来：

```python
async with self._lockout.guard(credentials.tenant_id, credentials.username):
    user_id = await self._users.verify_credentials(...)

return await self._users.get_active(user_id)
```

圈的范围是关键。图形验证码错**不算**一次输错 —— 不知道密码的人也能触发它，算进去就等于给了
任何人一个锁死别人账号的开关。邮箱登录圈的是验码那一步，不是查账号：查不到账号说明这个邮箱
没注册，那不是"输错了"。

**账号状态也在圈外**，所以 `verify_credentials` 只比密码、不判停用。判在里面的话，被停用的
人每登录一次就往锁定上走一格，第 5 次拿到的是"登录失败次数过多"，中间几次还会被 `_warn_remaining`
改写成"账号已停用，还可以再试 4 次"——这句会原样写进 `sys_logininfor`。代价是密码登录多一次
主键点查。

和 RuoYi 的三处不同：

- **key 带租户**（`auth:login-fail:<租户>:<身份>`）。RuoYi 只用账号名，多租户下两个租户的
  同名账号共用一个计数器。
- **锁上时是 429**，不是 401：凭据对不对已经不重要了，等一会儿再来就行。RuoYi 用的是它自己
  那套业务异常，HTTP 上分不出来。
- **手工解锁按身份，不只按账号名**（`DELETE /auth/lockout/{identity}`）。RuoYi 那条挂在
  `SysLogininforController` 上、只认 `userName`，而三种登录方式各按自己的身份计数，邮箱和
  短信锁上了在它那边没有解法。接口跟着计数器落在 auth，不在 logininfor。

计数器只有 TTL 到期和这条接口两种消法。没锁着也照常回成功：要的是"这个人现在能登录"，不是
"我刚才确实解开了一把锁"，为一个已经自己过期的计数器报错只会让管理员以为解锁失败。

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

- **续签不重查客户端。** 会话里存了 `client_id` / `client_key` / `device_type`，续签时原样
  带过去，不回头看这个端是不是被停用了（租户和账号都重查了）。停用一个端最长会多撑一个
  刷新令牌的有效期。两个会话时长同样原样带过去，但那一条是**有意的**，不是缺口：时长在
  登录那一刻定下，改 `sys_client` 只对之后的新登录生效（见"会话时长按端配"）。真去重查的话，
  要把"停用了就拒"和"时长改了不跟"这两件事分开处理。
- **续签路上的瞬时故障会让用户重新登录。** 刷新令牌是 `GETDEL` 取出即作废的，之后查库超时
  这类失败已经没法把它还回去，整条会话只能作废（见上面"刷新令牌一次性"）。同一个原因下，
  访问令牌过期那一刻并发发出的多个续签请求，只有一个成功，其余拿到 8888。要修得给旧访问
  令牌留一小段宽限期，让续签变成稀有动作。
- **`client_secret` 从来没被校验过。** 登录只认 `client_id`，任何人拿到它就能当那个端。
- **"停用账号立刻踢下线"还差最后一步。** 能力已经有了（`AuthService.kick_user`），但用户模块
  还没有"停用账号"这个接口，所以没地方调它。加的时候要注意方向：`auth` 已经 import 了 `user`
  的用例入口，`user` 反过来 import `auth` 就成环，得让 `user` 声明一个撤销会话的端口，或者发
  领域事件。在那之前，被停用的账号最多再撑一个访问令牌的有效期（默认 30 分钟），续签时重新
  查库才拦得住。
- **全站在线列表是租户内的，不跨租户。** 租户取调用者自己会话上的那个，平台级的"看所有租户"
  没做——那要先有平台管理员这个概念。
- **强退的权限判定只认超管 id。** 见上面"管理端强退"，角色模块落地后换掉那一个依赖。
- **登录路径上没有租户上下文。** 上下文由 `_enter_data_scope()` 在解析令牌那一步设，登录、
  注册、发码都发生在这之前，它们的查询一个租户条件都不会被自动补，租户要自己当参数传。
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
- **IP 归属地要自己接地址库。** `app/infra/ipregion.py` 留了 `RegionLookup` 端口，不接的话
  公网地址一律是"未知"，内网地址仍然认得出来。
- **活跃时间不做节流。** 开了 `AUTH_TRACK_LAST_SEEN` 就是每个请求一次写。要省的话可以加个
  "N 秒内只写一次"的窗口，代价是这一列的精度，以及闲置超时判定跟着变粗到同样的窗口。
- **闲置超时是被动生效的**，没有后台任务去扫。一条会话闲置到点之后，要等下一次有人用到它
  （校验令牌、续签）或者有人打开在线列表，才真的被清掉。在那之前它还占着两份索引，管理端
  不去看的话，redis 里的记录会留到刷新令牌过期。够用是因为清理成本落在读的那一侧，代价是
  "闲置多久算下线"这件事在没人看的时候不成立。
- **老会话在列表里看不见。** 加设备索引之前签发的令牌没有 sid，能正常用到过期，但不出现在
  在线设备里，也踢不掉。
- **没有第三方登录和租户下拉框**（RuoYi 的 `/auth/tenant/list`）。
- **手机验证码默认不真发**，`SMS_PROVIDER=log` 只把码写进日志。生产环境换成真实服务商前，
  这条登录路等于对任何能读日志的人开放。
- **注册开关是全局的**，RuoYi 放在 `sys_config` 里可以按租户配。配置模块落地后再细化。
- **注册不发令牌**，也不给新账号分配角色和部门。
- **人数上限在并发下会超一两个**：两个请求拿到同一个当前人数一起通过。要严格卡住得锁租户行。
- **只有登录加密了请求体，注册没有。** `/auth/login` 标了 `@api_encrypt()`，路由用同时继承
  `CryptoRoute` 和 `OperLogRoute` 的 `SecureRoute`（先解密再采集日志）。注册也传密码，要开的
  话在端点上加一行 `@api_encrypt()` 就够了，测试里用 `tests/encrypted_client.py` 的
  `post_encrypted` 发请求。
  代价是 `API_CRYPTO_PRIVATE_KEY` 成了每个环境的必填项，缺了应用直接起不来。
