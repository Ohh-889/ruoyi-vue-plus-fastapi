# config

参数配置上下文。对应 RuoYi 的 `sys_config` 和 `SysConfigController`。

一条参数就是一对键值：部署方在后台配一个开关或阈值，代码按键名读它，改完不用发版。参数属于
租户——同一个键名各租户可以配不同的值——不使用逻辑删除。

模块名是 `config`，和 `app/config.py`（进程启动时读的环境变量）不是一回事：那份是"这个进程怎么
跑"（端口、连接串、密钥），换一个值要重启；这份是"业务怎么算"，改完立刻生效，而且能按租户配。

## 对外入口

`service.py` 的 `ConfigService`，外部模块只调它，不碰 `models.py` / `repository.py` / `cache.py`。
读一个参数用 `value_of(键名)`，走缓存。目前还没有别的模块调它。

HTTP 接口都在 `/api/v1/system/config` 下，路径沿用 RuoYi 的写法，前端不用改：

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/list` | 参数分页列表 |
| POST | `/export` | 导出参数，xlsx |
| GET | `/configKey/{configKey}` | 按键名取参数值 |
| POST | `` | 新增参数 |
| PUT | `` | 修改参数 |
| PUT | `/updateByKey` | 按键名改参数值 |
| DELETE | `/refreshCache` | 清空本租户的参数缓存 |
| DELETE | `/{configIds}` | 删除，逗号分隔可批量 |
| GET | `/{configId}` | 参数详情 |

`/configKey/{configKey}` 只要求登录（`CurrentUserDep`），RuoYi 那条没挂任何权限——前端要靠它读
开关。**但登录这一层不能省**：租户条件靠当前会话补，不挂的话这个端点回的是所有租户的参数。

其余接口在权限点模块接入前由超级管理员门禁（`SuperAdminDep`）代管，RuoYi 那边是
`@SaCheckPermission("system:config:*")`。菜单和按钮权限点（`106`、`1031`~`1035`）在初始菜单数据
里已经有了。

导出文件里带着每个参数的键值，所以那条也挂超管，没有降到普通登录。

## 业务规则在哪

都在 `service.py`，三条：

- **键名在租户内唯一。** 数据库上还有一条 `(tenant_id, config_key)` 唯一约束兜底：并发的两个
  新增都能通过用例里的查重，只有数据库拦得住。RuoYi 那张表没有这条约束，重复之后"按键名取值"
  就成了两行里挑一行，取到哪一行看查询顺序。
- **内置参数（`configType = 'Y'`）不能删。** 它们是代码按键名读的，删掉之后那段代码拿到的是
  "没配过"，而不是一个错。键值照常允许改——能改才是配置的意义。
- **批量删除里出现库里没有的 id 时抛 404，整批都不删。** RuoYi 那边是静默跳过，但批量删是从
  列表页勾出来的，勾中的参数已经不在库里说明这一页数据过期了，静默成功会让操作者以为删掉了
  别的东西。

没配过的键名，`value_of` 和 `/configKey/{configKey}` 都回空串而不是 404，和 RuoYi 一致：调用方
多半是 `if 值 == "true"` 这类判断，为一个没配的开关抛异常会让整条业务路径挂在配置上。

## 缓存

`cache.py`，口径和 RuoYi 的 `CacheNames.SYS_CONFIG` 一致：key 是键名，值是键值，兜底 TTL 12 小时。
key 不带 `global:` 前缀，所以多租户部署下自动按租户隔离。

**没配过的键名也缓存成空串**，否则代码里一个写错的键名会让每次调用都打一次库，而那条查询永远
不会命中。所以 `ConfigCache.get` 分得清"没缓存过"（`None`）和"缓存过，是空的"（`""`）。

写入路径只让缓存失效，不把新值回填进去：回填要额外维护一条"写进缓存的和库里的一致"的路径，而
下一次读自己会把它建回来。改键名时新旧两个 key 都失效。

## 初始数据

`migrations/versions/f3b18c2a7d64_seed_initial_configs.py` 装 RuoYi 的那五条，键名、键值和主键
都照搬（主键的空档一样照搬，两边的库才对得上）。五条都是内置参数，删不掉，键值照常允许改。

| 键名 | 现在谁在读 |
| --- | --- |
| `sys.index.skinName` | 没有代码读，RuoYi 前端的主题设置 |
| `sys.index.sideTheme` | 同上 |
| `sys.oss.previewListResource` | 没有代码读，等 oss 模块接上预览 |
| `sys.account.registerUser` | 没有代码读，本项目读的是 `REGISTER_ENABLED` |
| `sys.user.initPassword` | 没有代码读，本项目读的是 `USER_IMPORT_DEFAULT_PASSWORD` |

**这五条现在改了都不生效**，管理页上看得见、改得动，但没有任何行为跟着变。装进来是为了和 RuoYi
的初始库对齐，接下来要按下面那条缺口把读取路径换过来。

## 和 RuoYi 不一样的两处

- **`PUT /updateByKey` 只收 `configKey` + `configValue`。** RuoYi 那条收整个 Bo 而且没标
  `@Validated`，于是一次"把某个开关打开"的调用能顺带把参数名称和备注清空。要改名称、是否内置
  这些，走 `PUT /system/config`。键名找不到时这里抛 404，RuoYi 落到一句"操作失败"。
- **键名卡了命名格式**（`constants.CONFIG_KEY_PATTERN`：字母开头，往后是字母、数字、点、下划线、
  连字符）。键名会拼进 redis 的缓存 key，也会被代码写死引用，混进空格和通配符之后排查起来没有
  任何线索。只卡新增和修改，`/configKey/{configKey}` 那条不卡：接管一个已经装了怪键名的库时，
  那些参数仍然读得出来。

## 已知缺口

- `REGISTER_ENABLED` 和 `USER_IMPORT_DEFAULT_PASSWORD` 还在 `app/config.py` 里，没有换成读这张
  表。换过来才能按租户配，而且不用重启，但那要改 auth、user 两个模块的读取路径，还要决定环境
  变量和表里的值谁优先。在那之前，上面表格里那两条键值是摆设。
- 权限点还没接，管理接口暂时由超管门禁代管，和其他管理模块一样。
