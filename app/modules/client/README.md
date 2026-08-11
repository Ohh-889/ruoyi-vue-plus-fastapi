# client

授权客户端上下文。对应 RuoYi 的 `sys_client`、`ISysClientService` 和 `SysClientController`。

一行 `sys_client` 是一个"端"：PC 后台、App、小程序各一行，各自开通哪些登录方式、令牌配多久、
停不停用，都记在这一行上。

## 对外入口

模块内两个 service，装配在模块根上的 `dependencies.py`（不是 `api/deps.py`：auth 模块要拿
`ClientServiceDep`，跨模块 import 对方的 `api/` 是不允许的）。外部模块只调它们，不要 import
`models.py` / `repository.py`：

- `ClientService.ensure_grant_allowed(client_id, grant_type)` —— 客户端存在、开通了这种授权
  类型、没被停用。三条里任意一条不满足都抛异常，通过时返回这个端是谁。调用方是
  `app/modules/auth/`（登录）。
- `ClientService` 的 `list_clients` / `get` / `iter_export_pages` —— 客户端管理页的查询。
- `ClientAdminService` —— 客户端管理的增删改，一次调用一个事务。

HTTP 接口在 `api/v1/routes.py`，路径和 RuoYi 的 `/system/client` 一一对应：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/system/client/list` | 分页列表 |
| POST | `/system/client/export` | 导出 xlsx |
| GET | `/system/client/{id}` | 详情 |
| POST | `/system/client` | 新增 |
| PUT | `/system/client` | 修改 |
| PUT | `/system/client/changeStatus` | 状态修改，按 clientId 定位 |
| DELETE | `/system/client/{ids}` | 批量软删除 |

权限点模块接入之前，这几条都由超级管理员门禁（`SuperAdminDep`）代管。

## client_id 是怎么来的

新增时按 RuoYi 的算法算出来：`md5(clientKey + clientSecret)`。请求体不收 `clientId`，让调用
方指定的话，两个端可以拿同一串登录，登录时取到哪一行全看数据库的心情。

**修改不重算。** 改了 key 或秘钥，`client_id` 保持新增时那一串：已经装出去的端拿的就是它，
跟着变等于让它们下一次登录全部被拒。所以这一列只在新增的那一刻和 key、秘钥有关系，之后是一个
不透明的标识。

客户端 key 全表唯一（RuoYi 的 `checkClickKeyUnique`），重复时 409。软删除掉的行不占用 key。

## grant_type 存成逗号分隔的字符串

一个端可以开通多种登录方式，种子数据里 PC 是 `password,social`，App 是 `password,sms,social`。
形状跟着 RuoYi 走，改成关联表就和存量数据、前端提交的格式都对不上了。

接口收的是 `grantTypeList` 数组（和 RuoYi 的 SysClientBo 一致），拼接在 `ClientAdminService`
里做。每一项都按 `^[a-z][a-z0-9_]*$` 卡格式：混进逗号或空白的话，存下来那一行会被
`Client.grant_types` 切成谁也匹配不上的碎片，而且只有登录时才发现。

**这一列决定的是"这个端开通了什么"，不是"服务端实现了什么"。** 后者在
`app/modules/auth/constants.py` 的 `GrantType`，两者都满足才登得进来。所以给 PC 端开邮箱
登录要手动改这一行：种子数据里没有 `email`，`ClientService` 会把它挡在门外。

判断"开通没开通"要**切开逐个比对**，不能像 RuoYi 那样用子串匹配：`sms` 会命中 `sms_code`，
空串则命中一切，等于谁都能绕过这道检查。解析在 `Client.grant_types`。

## 业务规则在哪

`models.py` 上一条：`Client.ensure_grant_allowed(grant_type)` —— 没开通抛
`GrantTypeNotAllowed`，停用抛 `ClientDisabled`。查不到那行是 `ClientService` 抛的
`ClientNotFound`，因为没有行也就没有实体。写那一路的两条在 `ClientAdminService`：key 唯一
（`ClientKeyDuplicated`）、要改的行得在（`ClientRecordNotFound`）。

登录路上的三个异常对外都很含糊：`ClientNotFound` 和 `GrantTypeNotAllowed` 共用一句
"客户端认证类型异常"（400）。分开写的话，拿一堆 client_id 挨个发一次登录，就能把这个部署开了
哪些端、每个端开通了哪些登录方式全问出来。是哪一种只写进异常消息，进日志不进响应。停用是
403：请求本身没毛病，是这个端被管理员停了，换参数重发也没用。

管理接口的 `ClientRecordNotFound` 就直说 404 了：那些接口只有超管进得来，含糊回一句只会让人
以为自己删成功了。

## 令牌有效期按端配

`active_timeout` / `timeout` 两列决定这个端签出来的两张令牌各自多久过期。解读在 `Client` 的
两个属性上：

| 列 | 属性 | 管哪张令牌 | 种子值 | 对应的全局配置 |
| --- | --- | --- | --- | --- |
| `active_timeout` | `Client.access_ttl` | 短令牌（访问令牌） | 1800 | `AUTH_ACCESS_TOKEN_EXPIRE_MINUTES`（30 分钟） |
| `timeout` | `Client.session_ttl` | 长令牌（刷新令牌） | 604800 | `AUTH_REFRESH_TOKEN_EXPIRE_DAYS`（7 天） |

**两组默认值精确相等**，这两列就是那两个全局时长按端拆开的版本。

`active_timeout` 这个名字来自 sa-token 的 `activeTimeout`（单令牌模型下的闲置超时）。这里是
access + refresh 双令牌，没有精确对应物：短令牌到期要靠续签换新，"多久得回来续一次"就是它在
这套模型下的意思。**真正的闲置超时是另一回事**，那个只有全局配置（`AUTH_IDLE_TIMEOUT_MINUTES`，
默认不判），不在这张表上。

**`-1` 和 `0` 都翻成 `None`，意思是不限。** `-1` 是这两列自己的约定（沿用 sa-token），`0` 一起
归进来是因为照字面算成"签发即过期"的话，这个端登进来的人第一个请求就是 401——那不会是任何人
配 0 的本意。

这两个值跟着 `AuthorizedClient` 交给 auth，由它在签发令牌时用（见那个模块 README 的"会话时长
按端配"）。**给出去的是 `timedelta | None` 而不是原始秒数**：上面那条解读属于本模块，传秒数
出去的话它迟早在调用方那边被重写一遍，而两边对 `-1` 理解不一致的后果是签出一批立刻失效、或者
永不过期的令牌。

改这两列**只对之后的新登录生效**，已经在线的会话不会中途换一套时长（sa-token 同理，时长是登录
那一刻定下的）。要让所有人立刻按新值来，得把他们踢下线。

## 和 RuoYi 的差异

- **列表不支持按客户端秘钥筛。** RuoYi 的 `buildQueryWrapper` 有这么一条等值条件，但管理页
  没有这个输入框，留着等于给出一个能逐个验证秘钥猜测的接口。前端照旧带这个参数不报错，不生效。
- **批量删除有一条不存在就整批都不删**（RuoYi 静默跳过）。批量删是从列表页勾出来的，勾中的行
  已经不在库里说明这一页的数据过期了，静默成功会让操作者以为自己删掉了别的东西。
- **导出的"授权类型"这一列有内容。** RuoYi 的 `queryList` 没像列表那样把 `grantType` 切开，
  它那边导出来这一列是空的。

## 已知缺口

- **`client_secret` 从来没被校验过。** 表里存的是明文（`pc123` / `app123`），登录只认
  `client_id`，管理接口和导出文件也照原样把它交出去（和 RuoYi 的 SysClientVo 一致）。真正要用
  它得先定下这是哪一种协议（OAuth2 client credentials？签名？），并且不能明文存。
- **`device_type` 没人读。** 在线会话列表（`auth/api/v1/schemas/user_online.py` 的
  `UserOnline.deviceType`）要显示它，现在填不出来：会话里没记是哪个端登的。
- **停用或删除一个端不会立刻踢下线。** 登录时查一次，之后会话躺在 redis 里不再校验，续签也不查
  （auth 的会话里没存 client_id）。最长会多撑一个刷新令牌的有效期。
- **客户端 id 没建唯一索引**，沿用 RuoYi 的表结构。应用侧靠 key 唯一 + 生成算法保证不重，直接
  改库塞进两行同 id 的话，`find_by_client_id` 会随机取到一行。
- `54dee4ab8dd7_seed_initial_clients.py` 初始化 PC 和 App 两个端，`client_id` 和 RuoYi 的种子
  数据一致（那两串是 RuoYi 手写进 SQL 的，不是用上面那个算法算出来的）。
