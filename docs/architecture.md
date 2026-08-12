# 架构决策

`AGENTS.md` 是每次写代码都要遵守的规则，这份文件是那些规则背后的理由。

**要新建目录、拆模块、加一层设施、动分层的时候读这里；日常写业务不需要。**

---

## 代码怎么摆

### 顶层

| 位置 | 装什么 |
| --- | --- |
| `app/main.py` | ASGI 入口，只有一个模块级 `app`。部署和测试都按 `app.main:app` 拿它 |
| `app/bootstrap.py` | 组装根：建 FastAPI、挂路由、登记异常映射和上行处理器、配日志 |
| `app/lifecycle.py` | 运行期资源的启停顺序（lifespan） |
| `app/config.py` | `Settings`（pydantic-settings），`get_settings()` 带 `lru_cache` |
| `app/api/` | 真正跨模块、不属于任何业务的接口层：汇总路由、共享依赖、异常处理器、中间件、health |
| `app/core/` | 技术内核：**无 IO、无连接**，import 就能用 |
| `app/infra/` | 技术设施：**碰 IO、持有连接**，要挂进 lifespan |
| `app/modules/<name>/` | 业务代码，一个限界上下文一个目录 |
| `app/shared/` | 3 个以上模块都要、且不属于任何上下文的东西（目前只有 `enums.py`） |

**这里不列 `core/` 和 `infra/` 下面有哪些文件。** 目录列表本身永远是最新的，抄进文档的那份
一定会过期，而过期的树比没有树更坏 —— 它会让人以为某个设施还不存在。要知道有什么，
`ls app/infra/`；要知道新东西该放哪，看下面的判据。

**新增业务模块不用改任何中央文件。** 模块在自己的根上摆一个 `manifest.py`，里面的 `MANIFEST`
声明它的 v1 路由和异常映射；`app/api/manifests.py` 扫 `app/modules/*/manifest.py` 自动发现，
挂路由的 `app/api/v1/router.py` 和登记映射的 `app/bootstrap.py` 各自向它要。

不维护一份模块名单，是因为名单只是把"会漏"这件事挪个位置。代价是发现失败会静默 —— 没写
manifest 的模块就是什么都不贡献，所以这条交给 `tests/test_conventions.py` 卡。

### 为什么按限界上下文垂直切分

而不是全局的 `app/domain/` + `app/application/`：企业项目的变更几乎总是"改某个业务"而不是
"改所有实体"，垂直切分让一次需求的改动集中在一个目录里，也让后面拆服务时可以整包搬走。
代价是模块间复用要走显式接口 —— 这个代价是想要的。

**路由也归模块，不放全局 `app/api/v1/endpoints/`。** 同一条理由对接口层同样成立：需求是
"给订单加个取消接口"，不是"改所有路由"。集中放的话，20 个模块之后 `endpoints/` 会变成一个
谁都不敢删文件的目录，拆服务时还要先把路由从里面捞出来。

注意**接口层这一层没有消失、职责一点没变**，只是物理位置跟着业务走。分层是逻辑概念，
不等于必须按层建顶级目录。

### 跨模块调用规则

A 模块只能通过 B 模块的**用例入口**（普通档的 `service.py`、复杂档的 `application/`）或领域
事件访问 B，**绝不允许** import 对方的其他任何文件。发现需要跨模块直连实体时，说明限界
上下文划错了，先讨论边界再动手。

复用对方的 schema 也不行 —— 那是 B 对**外部调用方**的契约，A 跟着它变等于把两个模块的发版
绑死；要什么字段就在自己这边声明。

---

## 业务模块分两档

**新模块一律从普通档起步，出现升档信号才拆成复杂档。** 分层是控制复杂度的工具，不是仪式：
给一个只有几十行规则的模块建四层目录，最后每个目录里躺着一个文件，阅读成本反而更高。

判据只有一句：**这块有没有"业务规则"（不变量、状态机、跨实体计算）？** 有规则就建模；
只是搬运数据、调用外部技术，就别建模。为空壳实体写三层胶水是本项目明确反对的。

### 普通档（默认）

适用：技术能力型模块（验证码、附件、短信）、配置字典类 CRUD、纯查询与报表模块。

```
app/modules/captcha/            # 现成范例
├── README.md              # 对外入口、业务规则在哪、已知缺口
├── api/
│   ├── deps.py            # 装配：接口 ← 实现。不随契约版本变，所以在 api/ 根上
│   └── v1/
│       ├── routes.py      # 路由：解析入参 → 调 service → 转响应（不含业务 if）
│       └── schemas.py     # 对外契约（Pydantic），改动 = 破坏兼容
├── service.py             # 用例编排：分几步、什么顺序、出错怎么办
├── repository.py          # 本模块的持久化，key 规范和 TTL 都收在这里
├── generators/            # 模块特有的能力实现，按需增删（一种实现一个文件）
├── constants.py           # 不需要配置化的常量（key 前缀、字符集）
└── exceptions.py          # 领域异常 + 它们的 HTTP 映射表
```

进不进 `v1/` 的判据：**这个文件会不会因为发 v2 而出现第二份。** 会的进 `v1/`，不会的留在
外面 —— 装配的是 service 和 repository，和契约版本无关。

**一个 HTTP 接口都没有的模块**（`user` / `tenant` / `client` 这类，只被别的模块调）不建
`api/`，装配放模块根上的 `dependencies.py`。

**平铺不等于不分层**，只是业务那几层不落成目录，职责对应关系一点没变：

| 文件 | 对应的层 |
| --- | --- |
| `api/v1/routes.py` / `api/v1/schemas.py` | 接口适配层 |
| `service.py` | 应用层（用例编排、事务边界） |
| `repository.py` / `generators/` | 基础设施层 |
| 业务规则 | 暂时寄居在 `service.py` 或值对象里 —— **长到第 4 条就该升档** |

普通档**允许 `service.py` 直接 import `repository.py`**：不建 Protocol 端口、不搞领域/ORM
双模型、不为对称造只有 getter 的实体。但那个装配口子不许省 —— 省掉之后测试只能
monkeypatch 模块属性，换个 import 写法就断（对照 `app.dependency_overrides`）。

### 复杂档

适用：有状态机、多条不变量、跨实体规则、要发领域事件的核心业务（订单、支付、库存、权限）。

```
app/modules/order/          # 现成范例，跑得通、有测试覆盖
├── README.md
├── domain/                 # 不 import 任何框架
│   ├── entities.py         # 实体，业务不变量在这里守
│   ├── value_objects.py    # 值对象（frozen dataclass）
│   ├── services.py         # 跨实体、放哪个实体都别扭的规则
│   ├── repositories.py     # 仓储**接口**（Protocol）
│   ├── ports.py            # 仓储之外的端口（发号器、外部服务）
│   ├── events.py           # 领域事件
│   └── exceptions.py       # 领域异常（不带 HTTP 状态码）
├── application/
│   ├── commands.py         # 写用例，事务边界
│   ├── queries.py          # 读用例，可绕开领域层直接查
│   └── dto.py              # 用例出入参（与 API schema 分开）
├── infrastructure/
│   ├── models.py           # ORM 模型（持久化关注点，不是领域实体）
│   ├── repositories.py     # 实现 domain 的 Protocol
│   └── ...                 # 外部服务适配器（短信、支付、对象存储）
└── api/
    ├── errors.py           # 领域异常 → HTTP 映射表
    ├── deps.py             # 装配：端口 ← 具体实现
    └── v1/
        ├── routes.py       # APIRouter(route_class=OperLogRoute)
        └── schemas.py      # 对外契约
```

### 升档信号（出现任意两条就动手）

- 业务规则超过 3 条，`service.py` 里开始出现成片的 `if`
- 出现状态机（一个 `status` 字段 + "什么状态能转到什么状态"的规则）
- 要发领域事件，或需要跨实体、跨聚合的一致性
- 同一个位置出现第二个**真实**实现（不是"以后可能有"）
- 想脱离 IO 单测业务规则，但查库和判断已经缠在一起

**升档是移动 + 重命名，不是重写**，一次提交做得完：`service.py` 拆成
`application/commands.py` + `domain/entities.py`，`repository.py` 拆成
`domain/repositories.py`（Protocol）+ `infrastructure/repositories.py`（实现）。
**别为了怕将来升档而提前升档。**

**降档同样允许**：需求砍掉后模块只剩 CRUD，就把四层收回平铺。只升不降的规范，半年后全项目
都是四层。

### 装配写哪个文件

每个模块从下往上是三层，**别的模块只能碰到下面两层**：

| 层 | 内容 | 谁能 import |
| --- | --- | --- |
| core | `service.py` / `repository.py` / `models.py` / `domain/` … | 所有人 |
| `dependencies.py` | 模块根上的 FastAPI 装配 | 所有人 |
| `api/` | 路由、schema、`api/deps.py`、展示用的 `labels.py` | **只有本模块**（组装根取 router 除外） |

装配写哪个文件，由**谁会用到它**决定，只有这两个去处：

| 谁会用到 | 写哪 | 例子 |
| --- | --- | --- |
| 别的模块也要拿 | 模块根 `dependencies.py` | `UserServiceDep`、`DictDataServiceDep`、`CurrentUserDep` |
| 只有本模块的路由用 | `api/deps.py` | `UserLabelsDep`、`MenuCallerDep`、`OrderRepositoryDep` |

**没有第三个去处。** 尤其不要写进 `api/v1/deps.py` —— 那个位置的含义是"发 v2 会出现第二份"，
但装配的是实现、不是契约，出 v2 不会有第二份。这条由 `tests/test_conventions.py` 卡。

反过来同样成立：**`dependencies.py` 不许 import 本模块的 `api/`。** 展示用的标签依赖
`api/labels.py`，所以 `XxxLabelsDep` 一律待在 `api/deps.py` —— 写进 `dependencies.py` 的话，
每个 import 本模块装配的人都会被**传递地**拖进本模块的 `api/`。

一个模块的装配确实需要劈成 `dependencies.py` + `api/deps.py` 两个文件时，**在文件顶部写清
合并会撞上哪个环** —— `menu` / `tenant` / `user` 三个模块就是这么劈的，理由各自写在文件上。

判据统一成一句话：**`api/` 是模块的私有面。**

### 两条路装同一张图时

同一张对象图被 HTTP 和 worker 两条路装配，**不要各写一遍**：抽成只收会话的纯函数放模块根的
`wiring.py`，两边共用。范例 `app/modules/notification/wiring.py`。

不抽的代价是实打实的：`DeliveryService` 的适配器表和模板注册表曾经在两边各写一遍，改一处漏
一处就是"接口投递走邮件、后台补投不走"这种只在一条路上复现的故障。

---

## 三种"数据对象"不要混用

| 对象 | 位置 | 职责 |
| --- | --- | --- |
| API Schema（Pydantic） | `<ctx>/api/v1/schemas.py` | 对外契约，**改动 = 破坏兼容**，受版本约束 |
| 应用层 DTO | `application/dto.py` | 用例出入参，与传输协议无关 |
| 领域实体/值对象 | `domain/` | 业务不变量，**不能**为了序列化改结构 |
| ORM 模型 | `infrastructure/models.py` | 表结构，为查询和索引服务 |

它们看起来字段重复 —— 这是刻意的。让实体直接当 ORM 模型或响应体，等于把数据库结构和
对外 API 焊死在业务规则上，是这类项目最常见的腐化起点。转换写在边界上（仓储负责
实体 ↔ ORM，接口层负责 DTO ↔ Schema）。

**上面这张表是复杂档的形状。普通档不建 `application/dto.py` 这一层**：用例的出入参就声明在
`service.py` 旁边（`captcha` 的 `Challenge`、`auth` 的 `credentials/`），单开一个目录时那里
只会躺着原样复制一遍字段的类。**升档触发点是出现第二个调用入口**：定时任务、CLI、消息
消费者要复用同一个用例时，才把它们收进 `application/dto.py`。

**但用例不返回 API Schema**，哪怕现在只有 HTTP 一个入口。schema 在 `api/v1/` 里，让
`service.py` 返回它等于把用例长在 v1 契约上，出 v2 时要么整条流程走两遍，要么 v2 被迫沿用
v1 的字段名。转换写在接口层：请求体上的 `to_*()`、响应体上的 `from_*()`。最小的范例是
`app/modules/captcha/`，`CaptchaResponse.from_challenge()` 一个方法就是契约和用例的全部接触面。

---

## `core/` 和 `infra/` 怎么分

**切分标准：会不会碰 IO / 持有连接。** 新加一个技术设施时按这张表放，不要按"感觉"。

| 目录 | 判据 | 例子 |
| --- | --- | --- |
| `core/` | 无 IO、无连接，import 就能用，单测里随便调 | 异常映射表、密码哈希、分页、operlog 采集端 + `LogSink` Protocol |
| `infra/` | 碰 IO、持有连接、要挂进 lifespan、测试里要换成 fake | redis 客户端、DB engine/session、MQ、对象存储、短信网关、`LogSink` 的落库实现 |

**不要用"技术 vs 业务"当标准** —— 这一层里全是技术，等于没有标准，最后什么都往 `core/` 扔。
换成这条判据以后结论很硬：`redis/client.py` 持有连接池、有 `close_redis_client()`，是 infra；
`redis/sequence.py` 自己不持有连接，但每次发号都要 `await redis.eval`，**做 IO 就是 infra**，
放 `core/` 会让 `core → infra` 反向依赖，把分层契约直接踩坏。

反过来 operlog **整个留在 `core/`**：它的 `StdoutSink` 只写 logger，不碰任何外部连接。
将来接数据库的 `DbSink` 才是 infra，届时放 `infra/operlog.py`，采集层一行不改。

### `infra/` 按设施建子包，一个设施一个包

`redis/` 已经是这个形状，新设施照抄：

- `<设施>/client.py`（或 `engine.py` / `session.py`）—— 设施本身，持有连接。
- `<设施>/<能力>.py` —— **建在这个设施上的能力**，一个能力一个模块（`redis/sequence.py`，
  以后的 `redis/lock.py`、`redis/ratelimit.py`）。
- `<设施>/__init__.py` —— **只导出设施本身**（`from app.infra.redis import PrefixedRedis`），
  能力走自己的路径（`from app.infra.redis.sequence import next_serial`）。都塞进包根会让
  `from app.infra.redis import next_serial` 读起来像 redis 自带命令，也让包根随能力增长无限膨胀。

**一个文件够用时不要建包**：某个设施只有一个客户端时就平铺成 `infra/<设施>.py`，长出第二个
文件再升级。`ipregion/` 走完过这一趟：只有一段"内网就不查"的判断时是单文件，接进 ip2region
的 xdb 之后才拆成 `ip_region.py` + `xdb.py`。

能力按**实现技术**归包而不是按能力平铺，是因为它们本来就是适配器：发号器换成数据库序列时，
新实现落在 `infra/db/sequence.py`，两个实现各自待在自己的技术包里，删掉旧的不牵连别人。
代价是 import 路径里出现了存储技术名 —— 可以接受，因为**领域层永远不 import 它们**
（只认自己 `domain/ports.py` 里的 Protocol），import 它们的只有模块自己的 infrastructure
适配器，那一层本来就该知道自己是 redis。

### 包再往下怎么拆文件

**默认一个类一个文件**，文件名是类名的蛇形写法。目录列表因此直接说明这个包里有什么，找一个
类不用先全文搜。不是类的东西（策略表、常量表）按"改动理由"各自成文件：`keyspec.py`（命令的
key 位置）和 `codec.py`（哪些类型能进 JSON）会独立生长，改它们的人不需要看懂客户端。

**例外是同一个机制拆不开的几块。** `_KeyPrefixMixin` / `PrefixedPipeline` / `PrefixedRedis`
后者直接构造前者、共用 mixin，分开要为循环 import 绕路，单独看任何一个也不成立，所以留在
`client.py` 一起读。判据是"分开之后还看得懂吗"，不是数类的个数。

这两条对**业务模块内的包**同样适用。`app/modules/auth/strategies/` 是现成范例：一种登录方式
一个模块（`password.py` / `email.py`），共同的 Protocol 在 `base.py`，`__init__.py` 只做
re-export 好让包外的 import 不跟着文件名变。加一种方式就是加一个文件，改一种不碰另一种。

### 进程入口

**第二个进程入口已经有了**（taskiq worker，`app/core/taskqueue/`）。三个文件各管一段，
不要合并也不要再拆：

| 文件 | 管什么 |
| --- | --- |
| `app/main.py` | 只有 `app = create_app()`。部署和测试按 `app.main:app` 这个名字拿它 |
| `app/bootstrap.py` | 组装：建 FastAPI、挂路由、登记异常映射和上行处理器、`setup_logging()` |
| `app/lifecycle.py` | 启停：lifespan 里资源的建立顺序和**关闭顺序** |

装配和启停分开，是因为它们的触发时机不同：组装每个进程一次，lifespan 在测试里每个
`TestClient` 都会跑一遍。把只该做一次的事（配日志、登记处理器）挪进 lifespan 会当场炸，
而报错读不出原因。

**`app/bootstrap.py` 保持单文件，不要升级成目录。** 业务对象图按模块就近放
`<模块>/wiring.py`，HTTP 和 worker 两条路各自往上包一层会话，组装根不需要知道它们的内部结构。

"先排空日志队列再关 redis"这类顺序知识只写在 `app/lifecycle.py`，不要散进各个入口。

### `app/shared/`

只有 **3 个以上模块出现同一个需求**时才往里放，而且里面只能是**没有业务语义**的东西。
`Money`、`BaseUser` 属于某个上下文，共享它等于把两个上下文焊死。两个模块各写一遍，比过早
统一便宜得多。现状只有 `enums.py`（`Status` 这种纯取值），门槛写在文件顶部。

---

## 依赖注入：什么时候才轮到 DI 容器

**默认用 FastAPI 的 `Depends`，不引入 `dependency-injector` 这类容器。**

最硬的理由是**请求级 scope**。整个事务模型建立在"一个请求一个会话、整张对象图共用它"上
（`infra/db/session.py`），靠的就是 `Depends` 默认 `use_cache=True`：`SessionDep` 在同一个请求里
解析多少次都是同一个会话对象，事务边界因此落得住。`dependency-injector` 没有请求 scope，
它的 `Factory` 每次解析都新建；换过去之后一个用例里的写操作会散进好几个事务，而**这种 bug
只在并发写和部分失败时才显形**。

原来的第二条触发条件（"出现第二个进程入口"）**已经发生了** —— taskiq worker。它没有把天平
推向容器，因为这个问题有更便宜的解法：把构造抽成只收会话的纯函数摆进 `wiring.py`，两边共用。

```python
# app/modules/notification/wiring.py —— HTTP 和 worker 共用这一份
def build_delivery_service(session: AsyncSession) -> DeliveryService: ...


# api/deps.py                  外面套 Depends(SessionDep)  → 请求级会话
# core/taskqueue/handlers.py   外面套自己开的会话           → 任务级会话
```

真到了非换容器不可那天，**优先看 `svcs`** —— 它有明确的请求 scope，且设计上和 `Depends` 共存
而不是取代。

**这个决定可以安全推迟**，因为 `Annotated[X, Depends(...)]` 是一层隔离带：换方案时端点签名
一行不动，只改各模块的装配文件和测试里 override 的写法（容器要用 `container.x.override(...)`，
`app.dependency_overrides` 那套 key 对 `Provide[...]` 不适用）。成本随模块数线性增长，不会
因为拖延而失控 —— 所以**不要为了"以后统一"提前引入**。

容器的代价也要摆在明处，别只看到"自动"：每个端点都要 `@inject`、每个模块都要登记进 wiring
列表，**这两样漏了都不报错**，拿到的是 `Provide` 标记对象本身，直到调它的方法才炸；而且
`Annotated` 里那个类型容器并不校验。再加上一个全局 `containers.py` 与本项目的垂直切分相冲
—— 加个模块要去改中央文件。

---

## 规则靠工具卡，不靠自觉

光写在文档里的禁令，半年内一定被破，这个项目已经验证过一次：「跨模块 import 对方 `api/`」
这条只写在几个文件的 docstring 里，结果被违反了 11 次。

所以规则分成两类，各有各的守卫：

### 依赖方向 → `import-linter`

契约写在 `pyproject.toml` 的 `[tool.importlinter]`，CI 每次跑 `uv run lint-imports`。现有五条：

| 契约 | 挡什么 |
| --- | --- |
| 装配层分层 | `dependencies.py` 之间逆向或成环 |
| 模块之间不许 import 对方的 `api/` | 私有面被跨模块拿走 |
| permission 不许 import auth | auth ↔ permission 死环 |
| infra / shared 不许 import 业务模块 | 设施反向依赖业务 |
| core 通用件不许 import 业务模块 | 同上，`core/taskqueue` 是明示的例外 |

它查的是**间接链**，不只是直接 import。比如把 `menu/api/deps.py` 合回 `menu/dependencies.py`，
报的是 `permission → menu → auth` 这条三跳环 —— 这类环人工 review 基本看不出来。

**被拦下时先读契约上方的注释**，那里写着这条边为什么不该存在。不要靠加 `ignore_imports`
绕过去 —— 要绕就得先说明白为什么这次是例外，并把理由写进注释。

### 文件摆放 → `tests/test_conventions.py`

import-linter 看不见"文件放在哪"，所以这几条走 pytest：

| 检查 | 挡什么 |
| --- | --- |
| 每个模块有 `README.md` | 接手的人只能靠通读代码复原对外入口和缺口 |
| 装配只在 `dependencies.py` / `api/deps.py` | 装配散开，跨模块能不能拿到某个依赖看不出来 |
| 有用例代码的模块有 `manifest.py` | 自动发现失败是静默的：路由不挂、异常映射不登记，模块测试却全绿 |
| 有用例代码的模块有镜像测试目录 | "这块测过没有"要靠翻遍 `tests/` 才知道 |

另有 `tests/api/test_manifests.py` 从另一头卡：定义了的路由和异常映射必须出现在某个 manifest
里 —— 上面那条只保证文件在，不保证内容全。

### 加规则前先跑一遍反证

不管加的是 import-linter 契约还是约定测试，**先故意写一行违规代码，确认它真的 BROKEN**。
一条永远 KEPT 的契约等于没有契约，而它会让人误以为这块被守着。
