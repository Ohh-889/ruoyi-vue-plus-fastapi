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
| 缓存 | redis-py asyncio（`app/infra/redis.py`） |
| Lint/Format | Ruff（line-length 100，规则 `E,F,I,UP,B`） |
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
│   ├── exception_handlers.py  # 按映射表把异常转成 HTTP 响应
│   └── v1/
│       ├── router.py       # 汇总 v1 各模块路由
│       └── endpoints/      # 只放不属于任何业务上下文的接口（health、根路由）
├── core/                   # 技术内核：无 IO、无外部连接，import 就能用
│   ├── exceptions.py       # 异常 → 状态码/对外文案 映射表
│   └── operlog/            # 操作日志（声明 / 拦截 / 落库 三层解耦）
└── infra/                  # 技术实现：持有连接、要挂进 lifespan
    ├── redis.py            # key 自动加前缀的客户端
    └── sequence.py         # 业务单号发号器（redis INCR）
```

`core/` 和 `infra/` 的分界见 2.5，两者都不含任何业务概念。

业务代码**按限界上下文垂直切分**，每个上下文内部再分层：

```
app/modules/<bounded_context>/          # 例：app/modules/user/
├── domain/
│   ├── entities.py         # 实体（有标识、有生命周期），业务不变量在这里守
│   ├── value_objects.py    # 值对象（不可变、按值相等），用 frozen dataclass
│   ├── services.py         # 领域服务：跨实体、放哪个实体都别扭的业务规则
│   ├── repositories.py     # 仓储 **接口**（Protocol），只描述领域需要什么
│   ├── ports.py            # 仓储之外的端口（发号器、外部服务），同样是 Protocol
│   ├── events.py           # 领域事件
│   └── exceptions.py       # 领域异常（不带 HTTP 状态码！）
├── application/
│   ├── commands.py         # 写用例：一个用例一个类/函数，是事务边界
│   ├── queries.py          # 读用例：可以绕开领域层直接查，不必强套聚合
│   └── dto.py              # 应用层出入参（与 API schema 分开，见 2.4）
├── infrastructure/
│   ├── models.py           # ORM 模型（持久化关注点，**不是**领域实体）
│   ├── repositories.py     # 仓储实现，实现 domain/repositories.py 的 Protocol
│   └── ...                 # 外部服务适配器（短信、支付、对象存储）
└── api/                    # 本上下文的接口层，跟着业务走而不是放全局 app/api/
    ├── errors.py           # 本模块领域异常 → HTTP 的映射表
    └── v1/
        ├── routes.py       # APIRouter(route_class=OperLogRoute)，只做解析/调用例/转响应
        ├── deps.py         # 装配：端口 ← 具体实现，全模块唯一一处
        └── schemas.py      # 对外契约（Pydantic），改动 = 破坏兼容
```

**现成的完整范例：`app/modules/order/`**（示例模块，接真业务时可以整个删掉）。新写模块时
照着它抄，比照着上面的树抄准确 —— 它是跑得通、有测试覆盖的。每个模块还要写一个
`README.md`，说明对外入口、发出的事件、业务规则在哪、有哪些临时实现。

**为什么按上下文切分而不是全局的 `app/domain/` + `app/application/`：** 企业项目的
变更几乎总是"改某个业务"而不是"改所有实体"，垂直切分让一次需求的改动集中在一个目录里，
也让后面拆服务时可以整包搬走。代价是模块间复用要走显式接口 —— 这个代价是想要的。

**路由也归模块，不放全局 `app/api/v1/endpoints/`：** 同一条理由对接口层同样成立 ——
需求是"给订单加个取消接口"，不是"改所有路由"。集中放的话，20 个模块之后 `endpoints/`
会变成一个谁都不敢删文件的目录，拆服务时还要先把路由从里面捞出来。
注意**接口层这一层没有消失、职责一点没变**，只是物理位置跟着业务走 —— 分层是逻辑概念，
不等于必须按层建顶级目录。

全局 `app/api/` 因此只留**真正跨模块、不属于任何业务**的东西：`router.py`（汇总挂载）、
`deps.py`、`exception_handlers.py`、`middleware/`，以及 health 这类无主接口。
新增业务模块时只动两处：`app/api/v1/router.py` 加一行 `include_router`，
`app/main.py` 加一行 `register_error_mappings`，其余全部写在模块自己的目录内。

**跨模块调用规则：** A 模块只能通过 B 模块的**应用层**入口或领域事件访问 B，
**绝不允许**跨模块 import 对方的 `domain/`、`infrastructure/` 或 `api/`。发现需要跨模块直连
实体时，说明限界上下文划错了，先讨论边界再动手。复用对方的 schema 也不行 —— 那是 B 对**外部
调用方**的契约，A 跟着它变等于把两个模块的发版绑死；要什么字段就在自己这边声明。

### 2.3 什么时候**不要**上 DDD

分层是为了控制复杂度，不是仪式。以下情况保持简单，别硬造：

- 纯技术设施（缓存客户端、日志、限流）→ 放 `app/core/`，它没有领域概念，不分层。
- 纯读接口 / 报表 → 走 `application/queries.py` 直接查库返回 DTO，**不要**为了对称先
  查出聚合再拆开。
- 真正的 CRUD 配置表（字典、参数配置）→ 允许应用层直接用仓储，不必造只有 getter 的实体。

判断依据：**这块有没有"业务规则"？** 有规则（不变量、状态机、计算）就建模；只有搬运
数据就别建模。为空壳实体写三层胶水是本项目明确反对的。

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

### 2.5 `core/` 和 `infra/` 怎么分，以及后面还会长出什么

**切分标准：会不会碰 IO / 持有连接。** 新加一个技术设施时按这张表放，不要按"感觉"。

| 目录 | 判据 | 例子 |
| --- | --- | --- |
| `core/` | 无 IO、无连接，import 就能用，单测里随便调 | 异常映射表、密码哈希、分页、operlog 采集端 + `LogSink` Protocol |
| `infra/` | 碰 IO、持有连接、要挂进 lifespan、测试里要换成 fake | redis 客户端、单号发号器、DB engine/session、MQ、对象存储、短信网关、`LogSink` 的落库实现 |

**不要用"技术 vs 业务"当标准** —— 这一层里全是技术，等于没有标准，最后什么都往 `core/` 扔。
换成这条判据以后结论很硬：`redis.py` 持有连接池、有 `close_redis_client()`，是 infra；
`sequence.py` 自己不持有连接，但每次发号都要 `await redis.eval`，**做 IO 就是 infra**，
放 `core/` 会让 `core → infra` 反向依赖，把下面第一条分层契约直接踩坏。

反过来 operlog **整个留在 `core/`**：它的 `StdoutSink` 只写 logger，不碰任何外部连接。
将来接数据库的 `DbSink` 才是 infra，届时放 `infra/operlog.py`，采集层一行不改。

**后面还会长出两个目录，到了再建，不要提前：**

1. 出现**第二个进程入口**（worker / CLI）→ 建 `app/bootstrap/`，把 lifespan 的启停顺序和
   "端口 ← 实现"的注入（`set_recorder(DbSink())` 这类）收敛到一处。否则组装逻辑会被复制，
   而"先排空日志队列再关 redis"这种知识必须只有一个家。
2. `infra/` 里同一类设施超过一个文件（DB 的 engine / session / base model / 自定义列类型）
   → 从平铺文件升级成子包 `infra/db/`，redis 同理。**一个文件够用时不要建包。**

另外，只有 **3 个以上模块出现同一个基类需求**时才提 `app/shared/`（`Entity`、`AggregateRoot`
这类），而且里面只能放**没有业务语义**的东西 —— `Money`、`BaseUser` 属于某个上下文，
共享它等于把两个上下文焊死。两个模块各写一遍基类，比过早统一便宜得多。

**依赖方向靠工具卡，不靠自觉。** 第一个业务模块落地时把 `import-linter` 配进 CI：

```toml
[[tool.importlinter.contracts]]
name = "分层：外层可以依赖内层，反之不行"
type = "layers"
layers = ["app.api", "app.infra", "app.core"]

[[tool.importlinter.contracts]]
name = "限界上下文之间互相隔离"
type = "independence"
modules = ["app.modules.order", "app.modules.user"]

[[tool.importlinter.contracts]]
name = "领域层不碰框架"
type = "forbidden"
source_modules = ["app.modules.*.domain"]
forbidden_modules = ["fastapi", "sqlalchemy", "redis", "app.infra"]
```

第 7 节那些禁令光写在文档里，半年内一定被破。`independence` 这条能在 CI 上直接挡住
"跨模块 import 对方 `domain/`"，比 code review 靠谱。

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

- 注释、docstring 用**中文**（与现有代码一致）。
- 每个模块顶部写模块 docstring：这个模块解决什么问题、**为什么这么设计**、
  权衡掉了什么。参考 `app/core/operlog/route.py` 开头"为什么不用中间件 / 为什么不用
  Depends"。这类记录能挡住后来人重复踩坑。
- 危险的开关必须在**代码、配置类、`.env.example`** 三处都写清风险
  （范例：`OPER_LOG_TRUST_PROXY`）。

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

### 3.4 全局单例的写法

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

同时在 `api/deps.py` 包一层 `Annotated[X, Depends(...)]`，好处是测试里能用
`app.dependency_overrides` 替换。新加的资源必须挂进 `main.py` 的 `lifespan`
并注意**关闭顺序**。

### 3.5 API 版本

- 新增版本：`app/api/v2/`，在 `app/api/router.py` 挂上，**v1 保持不动**。
- 已发布的 v1 契约只做**向后兼容**的修改（加可选字段可以，改字段名/类型/语义不行）。
- 路由前缀由 `settings.api_prefix` 控制，代码里不要硬编码 `/api`。
- 业务模块的版本目录跟着模块走（见 2.2）：`app/modules/<ctx>/api/v2/`。全局 `api/router.py`
  只负责挂载，某个模块出 v2 不需要建一整套全局 v2 骨架，也不影响别的模块。

---

## 4. 两个必须遵守的既有机制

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

### 4.2 Redis key 前缀（`app/infra/redis.py`）

所有 key 由 `PrefixedRedis` 在 `execute_command` 层统一加前缀。
**用到未登记的命令会抛 `UnmappedCommandError`** —— 这是设计如此。
正确做法是去 `KEY_SPEC` 按该命令真实的 key 位置补一条（注意 `_ONE/_ALL/_PAIRS/_TWO`
的语义），**绝不能**为了绕开报错去掉前缀或直连原生客户端。

---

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
- 静默吞异常且不记日志。
- 空 `except:` / 裸 `except Exception: pass`。
- 为了"以后可能用到"提前抽象出没有第二个实现的接口 —— YAGNI 优先于对称美。
