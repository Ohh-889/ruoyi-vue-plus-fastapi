# auth

认证上下文。对应 RuoYi 的 `AuthController` + `SysLoginService` + `SysRegisterService`。

已经做完：登录、登出、令牌续签、当前用户、注册。第三方登录、短信登录、租户下拉框还没有。

## 对外入口

| 接口 | 说明 |
| --- | --- |
| `POST /auth/login` | 账号密码登录，返回 `token` + `refreshToken` |
| `POST /auth/logout` | 退出登录，两张令牌一起作废 |
| `POST /auth/refreshToken` | 拿刷新令牌换一对新的 |
| `GET /auth/getUserInfo` | 当前登录用户，需要带令牌 |
| `POST /auth/register` | 自助注册，成功返回新账号的 `user_id` 和 `username` |

模块内的用例入口是 `service.py` 的 `AuthService`。图形验证码在 `modules/captcha`，
`GET /auth/code` 由那个模块提供，两边共用 `/auth` 前缀。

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
| `client_id` | 无 | 要先有 `sys_client` 表（客户端密钥、授权类型、按客户端配的令牌时长）。这个骨架没有多客户端概念 |
| `openid` | 无 | 只有微信小程序登录会填。没接第三方登录 |
| `scope` | 无 | **RuoYi 里也从没赋过值**，恒为 null |

判据是"这个字段现在有真实的值可填吗"。填不出来就不要留着占位：一个恒为 `null` 的字段，
调用方分不清是"这次没有"还是"永远没有"，只能两种都兼容。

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

编排在 `service.py`，具体规则各回各家：

- **验证码** —— `CaptchaService.enabled` 为真时才校验。开关只有验证码模块一处读得到，
  各调用方自己去读配置的话，迟早有个入口悄悄不再校验。
- **租户可用性** —— `TenantService.ensure_usable()`；注册还要判人数上限，走
  `ensure_can_accept_new_user()`。规则本体在 `Tenant` 实体上。
- **账号密码、账号状态** —— `UserService.authenticate()`。密码哈希不出 user 模块，
  auth 拿到的是 `AuthenticatedUser`。
- **注册开关** —— `AuthService.register` 第一件事就是看 `REGISTER_ENABLED`，关着直接抛
  `RegistrationDisabled`，不查库也不验验证码。
- **账号名唯一、密码哈希** —— `UserService.create()`。

账号名和密码的格式约束在 `constants.py` + `schemas.py`。注意**登录不套注册那套格式规则**，
只做一个防滥用的长度上限：存量账号（从 RuoYi 导过来的、管理员直接建的、规则改之前注册的）
不一定符合现在的规则，套上去就是让这批人登不进来。

## 校验顺序

登录：验证码 → 租户 → 账号密码 → 记最后登录 → 发令牌。

验证码最便宜，又正是用来挡批量重试的，放在查库之前；账号密码放最后，前面任何一步失败都
不该泄漏"这个账号存不存在"。代价是验证码验过就作废，后面任何一步失败用户都得换一张新图。

注册：开关 → 验证码 → 租户 → 账号名唯一 → 落库。

## 已知缺口

- **`getUserInfo` 的 `roles` / `buttons` 恒为空。** `sys_role`、`sys_menu` 还没建，接了角色
  模块之后从那边取。字段现在就在，因为前端无条件读它们。
- **停用账号不会立刻踢下线。** 会话躺在 redis 里不会自己失效，最多再撑一个访问令牌的
  有效期（默认 30 分钟），续签时重新查库才拦得住。要立刻生效得再存一份
  `user_id -> 令牌摘要` 的索引，按 user_id 反查会话并删掉。
- **不设当前租户上下文。** `infra/db/tenant.py` 的 ContextVar 没有在请求里设过，要按租户
  过滤的查询自己从 `CurrentUserDep` 拿 `tenant_id` 传进去。
- **没有登录日志。** RuoYi 有 `sys_logininfor`，这里只有操作日志（`@oper_log`）记了这次
  调用。登录失败次数因此也统计不出来，锁定账号这类策略无从谈起。
- **没有限流，也不锁账号。** 登录接口目前只有验证码挡着，密码可以无限试。接了限流设施要
  在这个接口上加。
- **单点登录没做。** 同一个账号可以同时登很多处，互不影响。要"顶号"同样得先有上面那份索引。
- **没有第三方登录、短信登录、租户下拉框**（RuoYi 的 `/auth/tenant/list`）。
- **注册开关是全局的**，RuoYi 放在 `sys_config` 里可以按租户配。配置模块落地后再细化。
- **注册不发令牌**，也不给新账号分配角色和部门。
- **人数上限在并发下会超一两个**：两个请求拿到同一个当前人数一起通过。要严格卡住得锁租户行。
- **请求体没加密。** RuoYi 的 `/auth/login`、`/auth/register` 标了 `@ApiEncrypt`。这里不标，
  是因为标了就必须配 `API_CRYPTO_PRIVATE_KEY`，否则应用启动失败，骨架不该逼所有部署先生成
  一对 RSA 密钥。要开的话：给路由换成同时继承 `CryptoRoute` 和 `OperLogRoute` 的类（两者都
  是包一层再调 `super()`，叠得起来），端点加 `@api_encrypt()`。
