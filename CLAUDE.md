# CLAUDE.md

给 Claude Code（以及任何接手这个仓库的人）的工作说明。

**这是一个要开源、要被企业真实使用的项目。** 判断标准不是"能跑"，而是"别人敢在生产环境
依赖它，敢在上面加需求"。任何一处偷懒都会被使用者放大。写之前先想清楚：这段代码三个月后
别人读到时，会不会需要来问你。

---

## 1. 项目概览

`skroc-fast` —— 基于 FastAPI 的企业级后端服务骨架。

| 项 | 选型 |
| --- | --- |
| Python | 3.12+（`.python-version`） |
| 包管理 | uv（**不要用 pip / poetry**，锁文件是 `uv.lock`） |
| Web | FastAPI + Uvicorn |
| 配置 | pydantic-settings（`app/config.py`） |
| 缓存 | redis-py asyncio（`app/infra/redis/`） |
| Lint/Format | Ruff（line-length 100，规则 `E,F,I,UP,B`） |
| 日志 | structlog + 标准 logging 桥接（`app/core/logger.py`） |
| 测试 | pytest + pytest-asyncio（`asyncio_mode = "auto"`） |

### 常用命令

```bash
uv sync                                   # 安装依赖
uv run uvicorn app.main:app --reload      # 本地启动
uv run pytest                             # 全量测试
uv run pytest tests/core/operlog -q       # 跑单个模块
uv run ruff check . && uv run ruff format --check .   # 提交前必跑
```

**交付前必须自己跑通 `pytest` + `ruff check` + `ruff format --check`。** 不要把
"你跑一下看看" 留给用户。

---

## 2. 架构：整洁架构 + DDD

### 2.1 唯一的硬规则：依赖方向向内

```
   接口适配层 (api/)  ──┐
                        ├──▶  应用层 (application/)  ──▶  领域层 (domain/)
   基础设施层 (infra/) ──┘                                      ▲
                                                                │
                        基础设施层实现领域层定义的接口 ───────────┘
```

- **领域层不 import 任何外层，也不 import 任何框架。** `domain/` 里出现
  `from fastapi import ...`、`from sqlalchemy import ...`、`from redis import ...`
  就是错的，没有例外。
- 领域层需要外部能力时，**自己定义 `Protocol` 端口**，由基础设施层实现（依赖倒置）。
  现成范例见 `app/core/operlog/recorder.py` 的 `LogSink`：采集层只认 Protocol，
  换成数据库落库时上层一行不改。
- 应用层可以 import 领域层，不能 import 基础设施层的**具体实现**，只能依赖端口。
- 接口层（`api/`）只做三件事：解析/校验入参、调用应用层用例、把结果转成响应。
  **接口层里不允许出现业务判断**（`if user.balance < amount` 这类必须在领域层）。

### 2.2 目录结构

现有的技术设施（框架相关、跨业务复用）：

```
app/
├── main.py                 # 应用入口：lifespan + 挂载 API_PREFIX
├── config.py               # Settings（pydantic-settings），get_settings() 带 lru_cache
├── api/                    # 接口适配层
│   ├── router.py           # 汇总各 API 版本
│   ├── deps.py             # 共享依赖（RedisDep 等）
│   ├── exception_handlers.py  # 按映射表把异常转成统一信封的 HTTP 响应
│   ├── middleware.py       # 全局中间件（给每个请求定 id 并带回响应头）
│   └── v1/
│       ├── router.py       # 汇总 v1 各模块路由
│       └── endpoints/      # 只放不属于任何业务上下文的接口（health、根路由）
├── core/                   # 技术内核：无 IO、无外部连接，import 就能用
│   ├── exceptions.py       # 异常 → 状态码/业务码/对外文案 映射表
│   ├── codes.py            # 与前端约定的协议码（成功码、登出/续签流程码）
│   ├── logger.py           # structlog + 标准 logging 的渲染链
│   ├── requestid.py        # 请求 id 上下文 + 给日志补 request_id 的处理器
│   ├── response.py         # 统一响应信封 R[T]
│   ├── pagination.py       # 分页入参 PageQuery / 出参 Page[T]
│   └── operlog/            # 操作日志（声明 / 拦截 / 落库 三层解耦）
└── infra/                  # 技术实现：持有连接、要挂进 lifespan
    └── redis/              # redis 设施：客户端 + 建在它上面的能力
        ├── __init__.py     # 只导出客户端，能力各走各的模块路径
        ├── client.py       # 前缀改写机制 + JSON 存取 + 批量删 + 单例
        ├── keyspec.py      # 每个命令的 key 长在第几个参数上
        ├── codec.py        # 哪些类型可以进 JSON 缓存
        └── sequence.py     # 业务单号发号器（redis INCR）
```

`core/` 和 `infra/` 的分界见 2.5，两者都不含任何业务概念。

业务代码**按限界上下文垂直切分**，一个上下文一个目录：`app/modules/<name>/`。
模块内部分几层看复杂度，两档规范见 2.3。

**为什么按上下文切分而不是全局的 `app/domain/` + `app/application/`：** 企业项目的
变更几乎总是"改某个业务"而不是"改所有实体"，垂直切分让一次需求的改动集中在一个目录里，
也让后面拆服务时可以整包搬走。代价是模块间复用要走显式接口 —— 这个代价是想要的。

**路由也归模块，不放全局 `app/api/v1/endpoints/`：** 同一条理由对接口层同样成立 ——
需求是"给订单加个取消接口"，不是"改所有路由"。集中放的话，20 个模块之后 `endpoints/`
会变成一个谁都不敢删文件的目录，拆服务时还要先把路由从里面捞出来。
注意**接口层这一层没有消失、职责一点没变**，只是物理位置跟着业务走 —— 分层是逻辑概念，
不等于必须按层建顶级目录。

全局 `app/api/` 因此只留**真正跨模块、不属于任何业务**的东西：`router.py`（汇总挂载）、
`deps.py`、`exception_handlers.py`、`middleware.py`，以及 health 这类无主接口。
新增业务模块时只动两处：`app/api/v1/router.py` 加一行 `include_router`，
`app/main.py` 加一行 `register_error_mappings`，其余全部写在模块自己的目录内。

**跨模块调用规则：** A 模块只能通过 B 模块的**用例入口**（普通档的 `service.py`、复杂档的
`application/`）或领域事件访问 B，**绝不允许**import 对方的其他任何文件。发现需要跨模块直连
实体时，说明限界上下文划错了，先讨论边界再动手。复用对方的 schema 也不行 —— 那是 B 对**外部
调用方**的契约，A 跟着它变等于把两个模块的发版绑死；要什么字段就在自己这边声明。

### 2.3 业务模块分两档：默认走普通档

**新模块一律从普通档起步，出现升档信号才拆成复杂档。** 分层是控制复杂度的工具，不是仪式：
给一个只有几十行规则的模块建四层目录，最后每个目录里躺着一个文件，阅读成本反而更高。

判据只有一句：**这块有没有"业务规则"（不变量、状态机、跨实体计算）？** 有规则就建模；
只是搬运数据、调用外部技术，就别建模。为空壳实体写三层胶水是本项目明确反对的。

#### 普通档（默认）：业务文件平铺，接口层进 `api/`

适用：技术能力型模块（验证码、附件、短信）、配置字典类 CRUD、纯查询与报表模块。

```
app/modules/captcha/            # 现成范例
├── README.md              # 对外入口、业务规则在哪、已知缺口
├── api/
│   ├── deps.py            # 装配：接口 ← 实现，全模块唯一一处。不随版本变
│   └── v1/
│       ├── routes.py      # 路由：解析入参 → 调 service → 转响应（不含业务 if）
│       └── schemas.py     # 对外契约（Pydantic），改动 = 破坏兼容
├── service.py             # 用例编排：分几步、什么顺序、出错怎么办
├── repository.py          # 本模块的持久化，key 规范和 TTL 都收在这里
├── generators/            # 模块特有的能力实现，按需增删（一种实现一个文件）
├── constants.py           # 不需要配置化的常量（key 前缀、字符集）
└── exceptions.py          # 领域异常 + 它们的 HTTP 映射表
```

`api/` 下的判据和复杂档一样：**这个文件会不会因为发 v2 而出现第二份**。会的进 `v1/`，
不会的留在外面 —— 装配的是 service 和 repository，和契约版本无关，所以 `deps.py` 在
`api/` 根上。**一个 HTTP 接口都没有的模块**（`user` / `tenant` / `client` 这类，只被别的
模块调）不建 `api/`，装配放模块根上的 `dependencies.py`。

**平铺不等于不分层**，只是业务那几层不落成目录，职责对应关系一点没变：

| 文件 | 对应的层 |
| --- | --- |
| `api/v1/routes.py` / `api/v1/schemas.py` | 接口适配层 |
| `service.py` | 应用层（用例编排、事务边界） |
| `repository.py` / `generators/` | 基础设施层 |
| 业务规则 | 暂时寄居在 `service.py` 或值对象里 —— **长到第 4 条就该升档** |

普通档**允许 `service.py` 直接 import `repository.py`**：不建 Protocol 端口、不搞领域/ORM
双模型、不为对称造只有 getter 的实体。但那个装配口子（`dependencies.py` 或
`api/deps.py`，按上面的判据选）**不许省** —— 省掉之后测试只能 monkeypatch 模块属性，换个
import 写法就断（对照 `app.dependency_overrides`）。

#### 复杂档：模块内分四层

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
│   └── exceptions.py       # 领域异常（不带 HTTP 状态码！）
├── application/
│   ├── commands.py         # 写用例，事务边界
│   ├── queries.py          # 读用例，可绕开领域层直接查
│   └── dto.py              # 用例出入参（与 API schema 分开，见 2.4）
├── infrastructure/
│   ├── models.py           # ORM 模型（持久化关注点，**不是**领域实体）
│   ├── repositories.py     # 实现 domain 的 Protocol
│   └── ...                 # 外部服务适配器（短信、支付、对象存储）
└── api/
    ├── errors.py           # 领域异常 → HTTP 映射表
    └── v1/
        ├── routes.py       # APIRouter(route_class=OperLogRoute)
        ├── deps.py         # 装配：端口 ← 具体实现
        └── schemas.py      # 对外契约
```

#### 升档信号（出现任意两条就动手）

- 业务规则超过 3 条，`service.py` 里开始出现成片的 `if`
- 出现状态机（一个 `status` 字段 + "什么状态能转到什么状态"的规则）
- 要发领域事件，或需要跨实体、跨聚合的一致性
- 同一个位置出现第二个**真实**实现（不是"以后可能有"）
- 想脱离 IO 单测业务规则，但查库和判断已经缠在一起

**升档是移动 + 重命名，不是重写**，一次提交做得完：`service.py` 拆成
`application/commands.py` + `domain/entities.py`，`repository.py` 拆成
`domain/repositories.py`（Protocol）+ `infrastructure/repositories.py`（实现）。
**别为了怕将来升档而提前升档** —— 那正是第 7 节 YAGNI 那条要拦的。

**降档同样允许**：需求砍掉后模块只剩 CRUD，就把四层收回平铺。只升不降的规范，半年后全项目
都是四层。

#### 两档共同的硬规则

1. 依赖方向向内（2.1）。普通档表现为 `router → service → repository`，反过来不行。
2. 接口层不写业务判断 —— 普通档的 `api/v1/routes.py` 同样一个业务 `if` 都不该有。
3. 跨模块只碰对方的 **core** 和 **`dependencies.py`** 两层，**`api/` 是模块的私有面**
   （见下面「装配写哪个文件」）。
4. 每个模块必须有 `README.md`：对外入口、业务规则在哪、已知的临时实现和缺口。
5. 测试目录镜像模块结构（第 5 节）。
6. 纯技术设施（缓存客户端、日志、限流）不进 `modules/`，按 2.5 的判据放 `core/` 或 `infra/`。

#### 装配写哪个文件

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
| 只有本模块的路由用 | `api/deps.py` | `UserLabelsDep`、`MenuCallerDep`、`TenantAdminServiceDep` |

反过来同样成立：**`dependencies.py` 不许 import 本模块的 `api/`。** 展示用的标签依赖
`api/labels.py`，所以 `XxxLabelsDep` 一律待在 `api/deps.py` —— 写进 `dependencies.py` 的话，
每个 import 本模块装配的人都会被**传递地**拖进本模块的 `api/`。

这两条都由 CI 卡（2.5 末尾）。判据统一成一句话：**`api/` 是模块的私有面。**

一个模块的装配确实需要劈成 `dependencies.py` + `api/deps.py` 两个文件时，**在文件顶部写清
合并会撞上哪个环** —— `menu` / `tenant` / `user` 三个模块就是这么劈的，理由各自写在文件上。

#### 两条路装同一张图时

同一张对象图被 HTTP 和 worker 两条路装配，**不要各写一遍**：抽成只收会话的纯函数放模块根的
`wiring.py`，两边共用。范例 `app/modules/notification/wiring.py`，理由见 2.5。

### 2.4 三种"数据对象"不要混用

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

### 2.5 `core/` 和 `infra/` 怎么分，以及后面还会长出什么

**切分标准：会不会碰 IO / 持有连接。** 新加一个技术设施时按这张表放，不要按"感觉"。

| 目录 | 判据 | 例子 |
| --- | --- | --- |
| `core/` | 无 IO、无连接，import 就能用，单测里随便调 | 异常映射表、密码哈希、分页、operlog 采集端 + `LogSink` Protocol |
| `infra/` | 碰 IO、持有连接、要挂进 lifespan、测试里要换成 fake | redis 客户端、单号发号器、DB engine/session、MQ、对象存储、短信网关、`LogSink` 的落库实现 |

**不要用"技术 vs 业务"当标准** —— 这一层里全是技术，等于没有标准，最后什么都往 `core/` 扔。
换成这条判据以后结论很硬：`redis/client.py` 持有连接池、有 `close_redis_client()`，是 infra；
`redis/sequence.py` 自己不持有连接，但每次发号都要 `await redis.eval`，**做 IO 就是 infra**，
放 `core/` 会让 `core → infra` 反向依赖，把下面第一条分层契约直接踩坏。

反过来 operlog **整个留在 `core/`**：它的 `StdoutSink` 只写 logger，不碰任何外部连接。
将来接数据库的 `DbSink` 才是 infra，届时放 `infra/operlog.py`，采集层一行不改。

**`infra/` 按设施建子包，一个设施一个包。** `redis/` 已经是这个形状，DB、MQ、对象存储进来时
照抄：

- `<设施>/client.py`（或 `engine.py` / `session.py`）—— 设施本身，持有连接。
- `<设施>/<能力>.py` —— **建在这个设施上的能力**，一个能力一个模块（`redis/sequence.py`，
  以后的 `redis/lock.py`、`redis/ratelimit.py`）。
- `<设施>/__init__.py` —— **只导出设施本身**（`from app.infra.redis import PrefixedRedis`），
  能力走自己的路径（`from app.infra.redis.sequence import next_serial`）。都塞进包根会让
  `from app.infra.redis import next_serial` 读起来像 redis 自带命令，也让包根随能力增长无限膨胀。
- 包**再往下默认一个类一个文件**，文件名是类名的蛇形写法。目录列表因此直接说明这个包里有
  什么，找一个类不用先全文搜。不是类的东西（策略表、常量表）按"改动理由"各自成文件：
  `keyspec.py`（命令的 key 位置）和 `codec.py`（哪些类型能进 JSON）会独立生长，改它们的人
  不需要看懂客户端。
- **例外是同一个机制拆不开的几块。** `_KeyPrefixMixin` / `PrefixedPipeline` / `PrefixedRedis`
  后者直接构造前者、共用 mixin，分开要为循环 import 绕路，单独看任何一个也不成立，所以留在
  `client.py` 一起读。判据是"分开之后还看得懂吗"，不是数类的个数。

能力按**实现技术**归包而不是按能力平铺，是因为它们本来就是适配器：发号器换成数据库序列时，
新实现落在 `infra/db/sequence.py`，两个实现各自待在自己的技术包里，删掉旧的不牵连别人。
代价是 import 路径里出现了存储技术名 —— 可以接受，因为**领域层永远不 import 它们**
（只认自己 `domain/ports.py` 里的 Protocol），import 它们的只有模块自己的 infrastructure
适配器，那一层本来就该知道自己是 redis。

**一个文件够用时不要建包**：某个设施只有一个 `client.py` 时就平铺成 `infra/<设施>.py`，
长出第二个文件再升级。

上面两条拆文件的规则对**业务模块内的包**同样适用。`app/modules/auth/strategies/` 是现成范例：
一种登录方式一个模块（`password.py` / `email.py`），共同的 Protocol 在 `base.py`，`__init__.py`
只做 re-export 好让包外的 import 不跟着文件名变。加一种方式就是加一个文件，改一种不碰另一种。

**第二个进程入口已经有了**（taskiq worker，`app/core/taskqueue/`）。当时预案是建
`app/bootstrap/` 收敛组装，实际没建 —— 业务对象图按模块就近放 `<模块>/wiring.py` 更省事，
两条路各自往上包一层会话（2.5）。`app/bootstrap/` 这个目录**不要再建**。

lifespan 的启停顺序仍然只有一个家：`app/main.py`。"先排空日志队列再关 redis"这类知识写在
那里，不要散进各个入口。

#### 依赖注入：什么时候才轮到 DI 容器

**默认用 FastAPI 的 `Depends`，不引入 `dependency-injector` 这类容器。**

最硬的理由是**请求级 scope**。整个事务模型建立在"一个请求一个会话、整张对象图共用它"上
（`infra/db/session.py`），靠的就是 `Depends` 默认 `use_cache=True`：`SessionDep` 在同一个请求里
解析多少次都是同一个会话对象，事务边界因此落得住。`dependency-injector` 没有请求 scope，
它的 `Factory` 每次解析都新建；换过去之后一个用例里的写操作会散进好几个事务，而**这种 bug
只在并发写和部分失败时才显形**。

原来写在这里的第二条触发条件（"出现第二个进程入口"）**已经发生了** —— taskiq worker。它没有
把天平推向容器，因为这个问题有更便宜的解法：**同一张对象图被两条路装配时，把构造抽成一个只
收会话的纯函数，摆在模块根的 `wiring.py`，两边共用。**

```python
# app/modules/notification/wiring.py —— HTTP 和 worker 共用这一份
def build_delivery_service(session: AsyncSession) -> DeliveryService: ...


# api/deps.py                  外面套 Depends(SessionDep)  → 请求级会话
# core/taskqueue/handlers.py   外面套自己开的会话           → 任务级会话
```

不抽的代价是实打实的：`DeliveryService` 的适配器表和模板注册表曾经在两边各写一遍，改一处漏
一处就是"接口投递走邮件、后台补投不走"这种只在一条路上复现的故障。

真到了非换容器不可那天，**优先看 `svcs`** —— 它有明确的请求 scope，且设计上和 `Depends` 共存
而不是取代。

**这个决定可以安全推迟**，因为 `Annotated[X, Depends(...)]` 是一层隔离带：换方案时端点签名
一行不动，只改各模块的 `api/deps.py` 和测试里 override 的写法（容器要用
`container.x.override(...)`，`app.dependency_overrides` 那套 key 对 `Provide[...]` 不适用）。
成本随模块数线性增长，不会因为拖延而失控 —— 所以**不要为了"以后统一"提前引入**。

容器的代价也要摆在明处，别只看到"自动"：每个端点都要 `@inject`、每个模块都要登记进 wiring
列表，**这两样漏了都不报错**，拿到的是 `Provide` 标记对象本身，直到调它的方法才炸；而且
`Annotated` 里那个类型容器并不校验。再加上一个全局 `containers.py` 与本项目的垂直切分相冲
——加个模块要去改中央文件。

另外，只有 **3 个以上模块出现同一个基类需求**时才提 `app/shared/`（`Entity`、`AggregateRoot`
这类），而且里面只能放**没有业务语义**的东西 —— `Money`、`BaseUser` 属于某个上下文，
共享它等于把两个上下文焊死。两个模块各写一遍基类，比过早统一便宜得多。

#### 依赖方向靠工具卡，不靠自觉

**已经配好了**：契约写在 `pyproject.toml` 的 `[tool.importlinter]`，CI 每次跑
`uv run lint-imports`。加规则改那里，别在文档里加一条"约定"就算数 —— 光写在文档里的禁令，
半年内一定被破，这个项目已经验证过一次：「跨模块 import 对方 `api/`」这条只写在几个文件的
docstring 里，结果被违反了 11 次。

现有五条：

| 契约 | 挡什么 |
| --- | --- |
| 装配层分层 | `dependencies.py` 之间逆向或成环 |
| 模块之间不许 import 对方的 `api/` | 私有面被跨模块拿走 |
| permission 不许 import auth | auth ↔ permission 死环 |
| infra / shared 不许 import 业务模块 | 设施反向依赖业务 |
| core 通用件不许 import 业务模块 | 同上，`core/taskqueue` 是明示的例外 |

它查的是**间接链**，不只是直接 import。比如把 `menu/api/deps.py` 合回 `menu/dependencies.py`，
报的是 `permission → menu → auth` 这条三跳环 —— 这类环人工 review 基本看不出来。

**加契约前先跑一遍反证**：故意写一行违规代码，确认它真的 BROKEN。一条永远 KEPT 的契约等于
没有契约，而它会让人误以为这块被守着。

**被拦下时先读契约上方的注释**，那里写着这条边为什么不该存在。不要靠加 `ignore_imports` 绕过
去 —— 要绕就得先说明白为什么这次是例外，并把理由写进注释。

---

## 3. 编码约定

这些不是偏好，是从现有代码里提炼的既定风格，新代码必须一致。

### 3.1 注释和文档

**注释解释「为什么」，不解释「做了什么」。** 代码本身说明做了什么。
现有代码的标准（照着这个水平写）：

```python
# 先排空操作日志队列再关 redis，顺序反了会丢掉最后一批
await close_recorder()
await close_redis_client()
```

- 注释、docstring 用中文（与现有代码一致）。
- 每个模块顶部写模块 docstring：这个模块解决什么问题，有哪些坑。
- 危险的开关必须在代码、配置类、`.env.example` 三处都写清风险
  （范例：`TRUST_PROXY`）。

**注释就是注释，不是设计文档。** 下面这些一律不要，它们让代码读起来像论证，而不像代码：

- **引用规范章节号**（"见 CLAUDE.md 2.3"、"按 2.5 的判据"）。规范会改、会重编号，代码里
  的引用会烂掉。要说就直接说结论：不写"普通档不建端口（CLAUDE.md 2.3）"，写"只有一个实现，
  不建接口"。
- **和外部框架对照**（"对标 RuoYi 的 RandomGenerator"、"hutool 那样一件件 setFont"）。
  只有当读者必须知道才写得对代码时才留，比如"字段名沿用 RuoYi CaptchaVo，迁过来不用改前端"。
  纯装饰性的对照全删。
- **加粗当强调用**。整个文件最多一两处真正的警告，其余去掉星号照样读得懂。
- **破折号接补充说明**（"……不阻塞——代价只有一次线程切换"）。断成两个句子。
- **"不是 A，而是 B"、"正是……的同一条理由"这类排比**，以及自问自答式的
  "**为什么 X**：……"。直接陈述事实。
- **为每个决定都论证一遍备选方案**。只有踩过坑、别人会重复踩的才写。

一条注释的合格线：**说清楚为什么，然后闭嘴。** 上面那段 `close_recorder()` 是标准长度。

#### 每个对外可见的名字都要说明用途

模块级常量、类型别名、函数、类、以及 `Annotated[...]` 依赖别名，**都要有一行说明它是干什么
用的**。用途不是实现：不写这个名字的代码怎么跑，写清楚它给谁用、什么时候该选它、有什么不
明显的前提。

```python
# key 的前缀和租户段由客户端自动加，业务侧写裸 key
RedisDep = Annotated[PrefixedRedis, Depends(get_redis_client)]
# 默认 SMS_PROVIDER=log，只把短信写进日志不往外发
SmsSenderDep = Annotated[SmsSender, Depends(get_sms_sender)]
```

函数用 docstring，一句话说清它解决什么问题；参数和返回值靠类型注解表达，不要在 docstring 里
再抄一遍类型。名字和类型已经说尽了的，**不要为了凑注释而复述**：

```python
# ✗ 复述，删掉
# 获取用户服务
def get_user_service(...) -> UserService: ...

# ✓ 说清了为什么这么装
def get_user_service(session: SessionDep, depts: DeptServiceDep) -> UserService:
    # service 和仓储共用这一个会话对象，事务边界因此落在用例上
    return UserService(session, UserRepository(session), depts)
```

判据：**读的人看完这行知不知道"什么时候该用它"。** 知道就够了，不知道就补一句。

### 3.2 类型

- **所有函数都要完整类型注解**，包括返回值和 `-> None`。
- 用 3.12 语法：`X | None`、`list[str]`、`StrEnum`、`Protocol`、`dataclass(slots=True)`。
- 需要前向引用时加 `from __future__ import annotations`。
- `Any` 只在与动态库（redis-py 的 `*args`）交界处使用，不许往业务代码里蔓延。

### 3.3 错误处理

- **领域异常在 `domain/exceptions.py` 定义，不带 HTTP 语义。** 由接口层统一映射成
  HTTP 状态码（异常处理器），领域层不该知道 404 是什么。
- 映射写在 `core/exceptions.py` 的 `ERROR_MAPPINGS` 一处，`api/exception_handlers.py`
  自动注册。**表放 core 是因为 operlog 也要用它算真实状态码**（core 不能 import api），
  否则审计日志会把 503 记成 500。新增映射只改这张表，别在接口里 try/except。
- **业务模块的领域异常**在自己的 `api/errors.py` 里声明映射（范例见 `modules/order`），
  由 `main.py` 调 `register_error_mappings()` 登记 —— core 不能 import modules，方向是反的。
  4xx 走 `logger.info` 不打堆栈：`OrderNotFound` 每天几千次，打堆栈会淹掉真正的故障。
- **对外文案必须是与异常无关的固定句子。** 原始异常带内网地址和端口，只进日志不进响应。
  503 还是 500 看**重试有没有用**：瞬时故障给 503 + `Retry-After`，代码 bug 给 500。
- 失败要**响亮**，不要静默兜底。参考 `UnmappedCommandError`：未登记的 redis 命令
  直接抛错而不是放行，"报错很吵，但错在开发期，不会带到线上"。
- 唯一允许吞异常的地方：**旁路逻辑不能影响主流程**（如操作日志采集失败只记
  `logger.exception`）。吞的时候必须记日志并写明为什么可以吞。

### 3.4 日志

**用 structlog，值走字段，不拼进句子。**

```python
import structlog

logger = structlog.get_logger(__name__)

logger.info("令牌已签发", user_id=user.id, client_id=client.id)  # ✓
logger.info("令牌已签发 user_id=%s", user.id)  # ✗
```

拼进句子的值在日志系统里只是一串文本，想按 `user_id` 捞出某个人的全部操作就只能写正则去猜。
`LOG_JSON=true` 时每条日志本身就是一个 JSON 对象，字段直接可查。

- **同一批字段重复出现就先 `bind`**：`log = logger.bind(connection_id=..., user_id=...)`，
  后面用 `log`。WebSocket 和 SSE 的连接循环是现成范例。
- **字段名用英文蛇形**，值保持原类型（`int` 就是 `int`，别 `str()`）。事件名是中文短句，
  说清发生了什么，不带变量。
- **异常用 `logger.exception(...)` 或 `exc_info=True`**，堆栈两种输出形态下都完整保留。
- **不要自己 `json.dumps` 再塞进消息**：整行本来就是 JSON，套两层的话采集器要解两次。
- 渲染链只在 `app/core/logger.py` 配置，由 `app/main.py` 和 taskqueue worker 两个进程入口
  各调一次 `setup_logging()`。**新增第三个进程入口时别忘了调**，否则那个进程的日志是标准库
  默认格式。
- 第三方库（uvicorn、SQLAlchemy）打的日志会被接进同一条链，不需要也不应该单独配。
  `sqlalchemy.engine` 的级别故意不钉死，`DATABASE_ECHO` 靠它生效。

### 3.5 全局单例的写法

需要脱离请求上下文使用的资源（定时任务、CLI、消息消费者拿不到 `Request`），
按 `infra/redis.py` / `core/operlog/recorder.py` 的既定模式来：

```python
_client: X | None = None


def get_x() -> X:  # 惰性创建，避免 import 期副作用
    ...
def set_x(x: X | None) -> None:  # 测试用：替换 / 传 None 重置
    ...
async def close_x() -> None:  # 在 lifespan 里关闭
    ...
```

同时在 `app/api/deps.py` 给一个 `Annotated[X, Depends(get_x)]` 别名，**`Depends` 里直接写
`get_x`，不要再包一层只做 `return get_x()` 的转发函数**。转发函数换不来任何东西：
`dependency_overrides` 的 key 可以是任何 callable，`dependency_overrides[get_x]` 本来就能替换。
包一层只会多出一个空函数和一条"它确实转发了"的同义反复测试。

非 HTTP 场景（定时任务、CLI、消息消费者）拿不到 `Request`，走不了依赖解析，靠 `set_x()` 换实现——
这是 `set_x()` 存在的理由，和 `Depends` 那条路无关，两者不要混为一谈。

新加的资源必须挂进 `main.py` 的 `lifespan` 并注意**关闭顺序**。

### 3.6 API 版本

- 新增版本：`app/api/v2/`，在 `app/api/router.py` 挂上，**v1 保持不动**。
- 已发布的 v1 契约只做**向后兼容**的修改（加可选字段可以，改字段名/类型/语义不行）。
- 路由前缀由 `settings.api_prefix` 控制，代码里不要硬编码 `/api`。
- 业务模块的版本目录跟着模块走（见 2.2）：`app/modules/<ctx>/api/v2/`。全局 `api/router.py`
  只负责挂载，某个模块出 v2 不需要建一整套全局 v2 骨架，也不影响别的模块。

---

## 4. 四个必须遵守的既有机制

### 4.1 操作日志（`app/core/operlog`）

写接口时：

```python
router = APIRouter(route_class=OperLogRoute)     # ← route_class 不从父路由继承，每个 router 都要写

@router.post("/users")
@oper_log("用户管理", business_type=BusinessType.INSERT, exclude_params=["id_card"])
async def create_user(...): ...
```

- **只标增删改、导入导出、授权。** 查询接口标了会撑爆日志表且无审计价值。
- `password` / `token` / `secret` 一类按子串自动脱敏；业务敏感字段用 `exclude_params` 补。
- 返回体大的接口加 `save_response=False`。
- 接数据库时实现一个 `LogSink` 用 `set_recorder()` 换掉，**采集层一行都不用改** ——
  改到 `route.py` / `payload.py` 说明方向错了。

### 4.2 Redis key 前缀（`app/infra/redis/`）

所有 key 由 `PrefixedRedis`（`client.py`）在 `execute_command` 层统一加前缀。
**用到未登记的命令会抛 `UnmappedCommandError`** —— 这是设计如此。
正确做法是去 `keyspec.py` 的 `KEY_SPEC` 按该命令真实的 key 位置补一条（注意
`_ONE/_ALL/_PAIRS/_TWO` 的语义），**绝不能**为了绕开报错去掉前缀或直连原生客户端。
补表不需要动 `client.py` —— 改到它说明这个命令的 key 位置切片规则表达不了，
那时才在 `_map_args` 里加分支（`SCAN` / `EVAL` 就是这么处理的）。

开了 `TENANT_ENABLED` 之后前缀里还有一段租户号，取自当前租户上下文。**新加 key 时要判断
它属于哪一类**：在"还不知道租户是谁"的时候读写的（会话、验证码、登录失败计数、限流），
命名空间用 `global:` 开头，不跟着租户走；登录之后才用到的业务缓存不加，默认隔离。判错的
后果是读不到自己刚写的东西，而且只在多租户部署上复现。

### 4.3 统一响应信封（`app/core/response.py`）

**所有接口返回 `{code, msg, data}`**，成功码固定 `"0000"`：

```python
@router.get("/orders/{serial}", response_model=R[OrderResponse])
async def get_order(serial: str, repo: OrderRepositoryDep) -> R[OrderResponse]:
    return R.ok(OrderResponse.from_view(view))
```

- **必须走 `response_model=R[X]`，不许返回 `JSONResponse`。** 返回 `Response` 实例会让
  FastAPI 跳过 `response_model` 的校验和序列化 —— 文档画的结构和真实返回的东西再没有任何
  东西保证一致，字段改了名 Swagger 照样显示旧的。这是"两个真相来源"，也是别的骨架里
  `Success(data=dict)` + 一套只给文档看的 `ResponseModel` 那种写法的根本毛病。
- **接口里不许出现 `R.fail`。** 抛领域异常，在模块的 `api/errors.py` 登记映射，由
  `app/api/exception_handlers.py` 统一转 —— 手写 `R.fail` 等于把业务判断写回接口层，
  而且这条错误不会进异常处理器的分级日志。`R.fail` 只有异常处理器能调。
- **HTTP 状态码照常给真实值**（404 就是 404，503 带 `Retry-After`），不搞"一律 200 靠 code
  区分"：那样网关和 APM 的错误率永远是 0，503 的重试语义、限流熔断全部失效，4.2 之上那套
  按"重试有没有用"分 503/500 的设计也白做。body 的 `code` 给前端做业务分支，HTTP 状态码
  给机器，各司其职。
- **业务码默认就是状态码的字符串形式，不要为每个场景编码。** 只有前端**拿到它要走一段特殊
  流程**时才在 `ErrorMapping` 里显式给 `code=Code.X`（令牌过期触发自动续签、强制登出弹框
  —— 一个 401 分不出这两种）。判断标准：前端拿到它只是弹个 `msg`，那就不需要码。
- 这类跨仓库的流程码集中在 `app/core/codes.py`，**但那不是全局错误码表** —— 一张列着所有
  模块所有错误的表会变成谁都不敢删的文件、把各模块发版绑死（同 2.2 不集中放路由的理由）。
  业务错误的对外表现由模块自己在 `api/errors.py`（普通档：`exceptions.py`）声明。
- **写状态码的地方一律用 `http.HTTPStatus`，不写字面量、也不自己定义一份常量。**
  `ErrorMapping(HTTPStatus.CONFLICT, ...)` 比 `ErrorMapping(409, ...)` 一眼看得懂在说什么，
  少见的码（409/422/423）尤其明显。它是 int 子类，`str()` 出来还是 `"409"`，业务码不受影响。
  例外只有**区间比较**：`if status_code >= 500` 保持字面量，写成
  `>= HTTPStatus.INTERNAL_SERVER_ERROR` 反而看不出这是在分 4xx / 5xx。
- 列表接口用 `R[Page[X]]`，`Page` 的四个字段名（`records/total/current/size`）**对齐前端
  表格组件**，不是命名偏好，改一个字母就是全站故障。
- `Code.SUCCESS` 与前端 `.env` 的 `VITE_SERVICE_SUCCESS_CODE` 是同一份契约，改它要两边一起改。
- **没登记的异常也套信封**（500 + "服务内部错误"），由 `handle_unexpected_error` 兜住。
  套信封藏不住 bug：starlette 的 `ServerErrorMiddleware` 调完处理器、把响应发出去之后仍然会
  重新抛出异常，uvicorn 照常打栈、APM 照常上报。不套的代价出现在最要命的时候，服务真崩了，
  客户端拿到的是纯文本 `Internal Server Error`，前端拦截器解析不出 code，弹给用户的是
  "网络异常"。`APP_DEBUG=true` 时那一层会绕过处理器直接回 traceback 页面，生产必须关掉。

---

### 4.4 租户隔离与审计填充（`app/infra/db/scoping.py`）

对应 RuoYi 的 `TenantLineInnerInterceptor` 和 `InjectionMetaObjectHandler`，监听器由
`main.py` 的 lifespan 显式装上。

- **继承 `TenantBase`（或 `TenantScoped`）就自动隔离，查询不要再写 `tenant_id ==`。**
  覆盖 select、只选列、`count`、`exists`、join、关系加载和 ORM 的 `update` / `delete`；
  `text()` 原生 SQL 和 Core `insert()` 不覆盖，那两种写法要自己带条件。
- **跨租户查询用 `stmt.execution_options(skip_tenant_filter=True)`**，不要去卸监听器，
  也不要改成原生 SQL 绕过。
- **没有租户上下文时一个条件都不补**（和 RuoYi 在租户 id 为空时忽略整张表一致）。所以
  登录、注册、发码这些拿到身份之前的查询仍然要把租户当参数传；也因此**需要登录的接口
  必须挂 `CurrentUserDep`**，漏挂等于这个端点看得见所有租户。
- 审计列 `create_by` / `update_by` / `create_dept` 自动填，取当前操作者上下文，拿不到就
  留空 —— 定时任务和脚本写进来的数据本来就没有操作人，不要编一个假 id。
- 上下文由请求入口设（`modules/auth/dependencies.py` 的 `_enter_data_scope`）。脱离请求的
  场景（定时任务、CLI、消息消费者）自己用 `tenant_scope()` / `operator_scope()` 开，
  **不要**用那两个 `set_*` 函数，它们不复位。

### 4.5 实时推送（`app/infra/realtime`）

- **下行信封必须带 `type`**，命名统一 `模块.资源.动作` 三级。`send_to_user` / `send_to_users`
  / `send_to_all` 的 `message_type` 是必填关键字参数。两级命名在模块多起来之后一定撞名，
  撞名的表现是前端把两个模块的消息当成同一种处理。
- **业务类型由各模块自己定**（`app/modules/message/constants.py` 是范例），**不许建全局类型
  表** —— 同 2.2 不集中放路由的理由。协议自己那三个（`system.connection.ready` /
  `system.connection.closed` / `system.message.error`）在 `realtime/constants.py`。
- **上行按 `type` 分发**，加一种能力等于加一个处理器加一行 `dispatcher.register(...)`，
  传输层一行不改。处理器是 controller：解 data、开数据层上下文、调用例、转回执。
  **业务规则不在处理器里**，在用例里 —— 同一个用例 HTTP 也要能调。
- 回执类型由传输层拼成命令类型加 `.result`，处理器不要自己声明第二套形状。
- **用例不写死消息类型。** 用例只知道"投给这些人"，`message_type` 在装配处绑
  （`app/modules/message/dependencies.py` 的 `_publish_direct`），换传输或者改类型名不用动
  业务规则。
- **投递是至多一次的**（Redis Pub/Sub：不存离线消息、不重放、不保证顺序）。必达的通知要先
  落库，再用推送提醒前端刷新。
- 上行处理器只在**启动时**登记（`app/main.py`），在请求里登记会让它们越积越多。

## 5. 测试

- 测试目录**镜像**源码目录：`app/api/v1/endpoints/health.py` → `tests/api/v1/test_health.py`，
  业务模块同理 `app/modules/order/domain/` → `tests/modules/order/domain/`（跟着模块一起切分，
  不要把所有模块的测试堆在一个大平层里）。
- `asyncio_mode = "auto"`，async 测试不用加 `@pytest.mark.asyncio`。
- 用 `tests/conftest.py` 的 `client` / `v1_prefix` fixture；`TestClient` 必须用
  上下文管理器（否则 lifespan 不执行）。
- 单测用 `fakeredis`，不依赖真实 redis 服务。
- 测试名说明**行为**，不是方法名：`test_decorator_returns_the_same_function`
  比 `test_oper_log` 好。断言前空一行分隔 arrange / act / assert（见现有测试）。
- **领域层必须是纯单测**：不起 app、不连 IO。做不到说明领域层漏了框架依赖，回去修架构。
- 每个 bug 修复都要有一条会因该 bug 失败的回归测试。

---

## 6. 协作约定

- **提交信息用英文 Conventional Commits**：`feat(api): add versioned v1 routing`、
  `test(core): cover redis key mapping`。作用域用模块名。
- 未经要求不要 `git commit` / `git push`。
- 改动要**小而完整**：一次提交只做一件事，但那件事要连测试和文档一起做完。
- 改了行为就同步改 `README.md` / `.env.example`；新增配置项必须两处都加（`config.py`
  和 `.env.example`），并写清默认值的理由。
- `migrations/` 是生成物，不手改（`.vscode/settings.json` 和 ruff 都已排除）。

## 7. 明确禁止

- 领域层 import 框架（fastapi / sqlalchemy / redis）。
- 实体同时充当 ORM 模型或 API 响应体。
- 接口层里写业务判断。
- 跨模块直接 import 对方的 `domain/` 或 `infrastructure/`。
- 为绕开 `UnmappedCommandError` 而跳过 key 前缀。
- 给查询接口加 `@oper_log`。
- 接口里返回 `JSONResponse`（绕开 `response_model`，让文档和实现分家）。
- 在 endpoint 里写 `R.fail(...)` 而不是抛领域异常。
- 静默吞异常且不记日志。
- 空 `except:` / 裸 `except Exception: pass`。
- 为了"以后可能用到"提前抽象出没有第二个实现的接口 —— YAGNI 优先于对称美。
- 引入 DI 容器（`dependency-injector` 一类）—— 它没有请求 scope，会拆散事务边界（2.5）。
- 跨模块 import 对方的 `api/`（含 `api/deps.py`、`api/labels.py`、`api/v1/schemas`）。
  跨模块只走对方的 core 和 `dependencies.py`。
- 在 `dependencies.py` 里 import 本模块的 `api/` —— 会把它的每个使用者都拖进本模块的 `api/`。
- 给 `api/deps.py` 里的依赖包一层只做 `return get_x()` 的转发函数（3.5）。
- 用 `logging.getLogger()`，或者把值拼进日志消息而不是用 structlog 的字段（3.4）。
- 同一张对象图在 HTTP 和 worker 两条路各装配一遍，而不抽 `wiring.py`（2.3）。
- 加一条 `import-linter` 契约却不先写一行违规代码验证它会 BROKEN。
- 建一张全局的实时消息类型表，或者把某个模块的 `type` 常量放进 `core/` / `infra/`。
