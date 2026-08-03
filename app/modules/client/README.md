# client

授权客户端上下文。对应 RuoYi 的 `sys_client` 和 `ISysClientService`。

一行 `sys_client` 是一个"端"：PC 后台、App、小程序各一行，各自开通哪些登录方式、令牌配多久、
停不停用，都记在这一行上。当前有表结构和用例两层，还没有自己的 HTTP 接口。

## 对外入口

`service.py` 的 `ClientService`，外部模块只调它，不要 import `models.py` / `repository.py`：

- `ensure_grant_allowed(client_id, grant_type)` —— 客户端存在、开通了这种授权类型、没被停用。
  三条里任意一条不满足都抛异常，通过时不返回任何东西。

现在的调用方是 `app/modules/auth/`（登录）。客户端管理的增删改查随后台管理一起做。

## grant_type 存成逗号分隔的字符串

一个端可以开通多种登录方式，种子数据里 PC 是 `password,social`，App 是 `password,sms,social`。
形状跟着 RuoYi 走，改成关联表就和存量数据、前端提交的格式都对不上了。

**这一列决定的是"这个端开通了什么"，不是"服务端实现了什么"。** 后者在
`app/modules/auth/constants.py` 的 `GrantType`，两者都满足才登得进来。所以给 PC 端开邮箱
登录要手动改这一行：种子数据里没有 `email`，`ClientService` 会把它挡在门外。

判断"开通没开通"要**切开逐个比对**，不能像 RuoYi 那样用子串匹配：`sms` 会命中 `sms_code`，
空串则命中一切，等于谁都能绕过这道检查。解析在 `Client.grant_types`。

## 业务规则在哪

`models.py` 上一条：`Client.ensure_grant_allowed(grant_type)` —— 没开通抛
`GrantTypeNotAllowed`，停用抛 `ClientDisabled`。查不到那行是 `ClientService` 抛的
`ClientNotFound`，因为没有行也就没有实体。

前两个异常对外是**同一句话**（"客户端认证类型异常"，400）。分开写的话，拿一堆 client_id 挨个
发一次登录，就能把这个部署开了哪些端、每个端开通了哪些登录方式全问出来。是哪一种只写进异常
消息，进日志不进响应。停用是 403：请求本身没毛病，是这个端被管理员停了，换参数重发也没用。

## 已知缺口

- **没有接口层。** 客户端的增删改查、启用停用都还没做，只能直接改库或者跑迁移。
- **`client_secret` 从来没被校验过。** 表里存着明文的 `pc123` / `app123`，登录只认 `client_id`。
  真正要用它得先定下这是哪一种协议（OAuth2 client credentials？签名？），并且不能明文存。
- **`active_timeout` / `timeout` 两列没人读。** 令牌有效期目前是全局配置
  （`AUTH_ACCESS_TOKEN_EXPIRE_MINUTES` / `AUTH_REFRESH_TOKEN_EXPIRE_DAYS`），不按端区分。
  要按端配，得让 auth 在签发时拿到这两个值。
- **`device_type` 没人读。** 在线会话列表（`auth/api/v1/schemas/user_online.py` 的 `UserOnline.deviceType`）要显示
  它，现在填不出来：会话里没记是哪个端登的。
- **停用一个端不会立刻踢下线。** 登录时查一次，之后会话躺在 redis 里不再校验，续签也不查
  （auth 的会话里没存 client_id）。最长会多撑一个刷新令牌的有效期。
- **客户端 id 没建唯一索引**，沿用 RuoYi 的表结构。重复的行会被 `find_by_client_id` 随机取到
  一行。
- `54dee4ab8dd7_seed_initial_clients.py` 初始化 PC 和 App 两个端，`client_id` 和 RuoYi 的种子
  数据一致。
