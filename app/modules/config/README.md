# config

参数配置上下文。对应 RuoYi 的 `sys_config` 和 `SysConfigController`。

一条参数就是一对键值：部署方在后台配一个开关或阈值，代码按键名读它，改完不用发版。参数属于
租户——同一个键名各租户可以配不同的值——不使用逻辑删除。

模块名是 `config`，和 `app/config.py`（进程启动时读的环境变量）不是一回事：那份是"这个进程怎么
跑"（端口、连接串、密钥），换一个值要重启；这份是"业务怎么算"，改完立刻生效，而且能按租户配。

## 对外入口

`service.py` 的 `ConfigService`，外部模块只调它，不碰 `models.py` / `repository.py` / `cache.py`。
装配别名在模块根的 `dependencies.py`（`ConfigServiceDep`），不在 `api/deps.py`——那是本模块的
私有面，而 auth 和 user 都要读参数。

读一个参数用 `value_of(键名, default=兜底)`，开关用 `flag_of(键名, default=兜底)`，都走缓存。
两个 `default` 收的是环境变量里那份兜底值，键名不在表里时用它，见下面"两条键值和环境变量"。

**读到的是哪家租户的值，由调用时的租户上下文决定。** 登录之后的路径不用管，上下文由
`CurrentUserDep` 设好了；登录之前的路径（注册）自己用 `tenant_scope(租户号)` 圈出来，不圈的话
查询一个租户条件都不补、缓存 key 也少一段租户号，读到的是随便哪家的那一行。

代码按键名读参数的这条路单独测在 `tests/modules/config/test_reading.py`。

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

其余接口各卡一个权限码（`ConfigPerm`），取值逐字对齐 RuoYi 的
`@SaCheckPermission("system:config:*")`。菜单和按钮权限点（`106`、`1031`~`1035`）在初始菜单数据
里已经有了。

`/refreshCache` 卡的是 `remove` 不是 `edit`，跟着 RuoYi：清缓存和删参数一样能把线上配置搞没。

导出文件里带着每个参数的键值，所以那条卡导出权限，没有跟着 `/configKey` 降到普通登录。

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

没配过的键名，`value_of` 回调用方给的兜底值（不给就是空串），`/configKey/{configKey}` 回空串，
都不是 404，和 RuoYi 一致：调用方多半是 `if 值 == "true"` 这类判断，为一个没配的开关抛异常会让
整条业务路径挂在配置上。管理页上把值清空等同于"这一条没配"，也走兜底。

`flag_of` 只认 `"true"`（大小写和两边空格不计），取值范围沿用参数备注里写的 `true开启，
false关闭`。填了别的词一律算关：把开关填成 `1` 的人想要的是"开"，但那时业务已经按"关"跑了
几天，不如让它一开始就关得明明白白。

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
| `sys.account.registerUser` | `auth` 的注册用例，每次注册读一次 |
| `sys.user.initPassword` | `user` 的导入用例，一次导入读一次 |

前三条现在改了不生效，管理页上看得见、改得动，但没有任何行为跟着变。装进来是为了和 RuoYi 的
初始库对齐。

## 两条键值和环境变量

后两条各自还有一个同名的环境变量（`REGISTER_ENABLED`、`USER_IMPORT_DEFAULT_PASSWORD`）：

- **表里配了就用表里的**，按租户配、改完立刻生效，这是常路。
- **表里没有这个键名（或者值被清空了）才用环境变量。** 兜的是接管一个已有的库、
  `alembic stamp head` 跳过了初始数据这类情形——那时不该让注册开关和初始密码变成空的。

初始数据里这两条的值（`false` / `123456`）和环境变量的默认值一致，所以正常装出来的库两条路
读到的是同一个东西。

代价是同一个开关有两个来源：**表里有值的时候改环境变量不生效**，排查"我改了怎么没变"要先看
参数管理页。键名写死在 `constants.py` 的 `REGISTER_USER_KEY` / `INIT_PASSWORD_KEY`，不在各调用方
各写一遍字面量——写错的表现是静默按兜底值跑，没有任何一处会报错。

## 和 RuoYi 不一样的两处

- **`PUT /updateByKey` 只收 `configKey` + `configValue`。** RuoYi 那条收整个 Bo 而且没标
  `@Validated`，于是一次"把某个开关打开"的调用能顺带把参数名称和备注清空。要改名称、是否内置
  这些，走 `PUT /system/config`。键名找不到时这里抛 404，RuoYi 落到一句"操作失败"。
- **键名卡了命名格式**（`constants.CONFIG_KEY_PATTERN`：字母开头，往后是字母、数字、点、下划线、
  连字符）。键名会拼进 redis 的缓存 key，也会被代码写死引用，混进空格和通配符之后排查起来没有
  任何线索。只卡新增和修改，`/configKey/{configKey}` 那条不卡：接管一个已经装了怪键名的库时，
  那些参数仍然读得出来。

## 已知缺口

- 参数值只有字符串一种形态，`flag_of` 之外没有数字、时长、JSON 的读法。真需要时在
  `service.py` 上加，别让各调用方各写一遍 `int(...)` 和它的异常处理。
