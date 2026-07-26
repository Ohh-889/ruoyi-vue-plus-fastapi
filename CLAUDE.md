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
| 缓存 | redis-py asyncio（`app/core/redis.py`） |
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
│   └── v1/
│       ├── router.py       # 汇总 v1 各模块路由
│       └── endpoints/      # 一个业务模块一个文件
└── core/                   # 跨模块技术设施，不含任何业务概念
    ├── redis.py            # key 自动加前缀的客户端
    └── operlog/            # 操作日志（声明 / 拦截 / 落库 三层解耦）
```

业务代码**按限界上下文垂直切分**，每个上下文内部再分层：

```
app/modules/<bounded_context>/          # 例：app/modules/user/
├── domain/
│   ├── entities.py         # 实体（有标识、有生命周期），业务不变量在这里守
│   ├── value_objects.py    # 值对象（不可变、按值相等），用 frozen dataclass
│   ├── services.py         # 领域服务：跨实体、放哪个实体都别扭的业务规则
│   ├── repositories.py     # 仓储 **接口**（Protocol），只描述领域需要什么
│   ├── events.py           # 领域事件
│   └── exceptions.py       # 领域异常（不带 HTTP 状态码！）
├── application/
│   ├── commands.py         # 写用例：一个用例一个类/函数，是事务边界
│   ├── queries.py          # 读用例：可以绕开领域层直接查，不必强套聚合
│   └── dto.py              # 应用层出入参（与 API schema 分开，见 2.4）
└── infrastructure/
    ├── models.py           # ORM 模型（持久化关注点，**不是**领域实体）
    ├── repositories.py     # 仓储实现，实现 domain/repositories.py 的 Protocol
    └── ...                 # 外部服务适配器（短信、支付、对象存储）
```

**为什么按上下文切分而不是全局的 `app/domain/` + `app/application/`：** 企业项目的
变更几乎总是"改某个业务"而不是"改所有实体"，垂直切分让一次需求的改动集中在一个目录里，
也让后面拆服务时可以整包搬走。代价是模块间复用要走显式接口 —— 这个代价是想要的。

**跨模块调用规则：** A 模块只能通过 B 模块的**应用层**入口或领域事件访问 B，
**绝不允许**跨模块 import 对方的 `domain/` 或 `infrastructure/`。发现需要跨模块直连
实体时，说明限界上下文划错了，先讨论边界再动手。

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
| API Schema（Pydantic） | `api/v1/schemas/` | 对外契约，**改动 = 破坏兼容**，受版本约束 |
| 应用层 DTO | `application/dto.py` | 用例出入参，与传输协议无关 |
| 领域实体/值对象 | `domain/` | 业务不变量，**不能**为了序列化改结构 |
| ORM 模型 | `infrastructure/models.py` | 表结构，为查询和索引服务 |

它们看起来字段重复 —— 这是刻意的。让实体直接当 ORM 模型或响应体，等于把数据库结构和
对外 API 焊死在业务规则上，是这类项目最常见的腐化起点。转换写在边界上（仓储负责
实体 ↔ ORM，接口层负责 DTO ↔ Schema）。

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
- 失败要**响亮**，不要静默兜底。参考 `UnmappedCommandError`：未登记的 redis 命令
  直接抛错而不是放行，"报错很吵，但错在开发期，不会带到线上"。
- 唯一允许吞异常的地方：**旁路逻辑不能影响主流程**（如操作日志采集失败只记
  `logger.exception`）。吞的时候必须记日志并写明为什么可以吞。

### 3.4 全局单例的写法

需要脱离请求上下文使用的资源（定时任务、CLI、消息消费者拿不到 `Request`），
按 `core/redis.py` / `core/operlog/recorder.py` 的既定模式来：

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

### 4.2 Redis key 前缀（`app/core/redis.py`）

所有 key 由 `PrefixedRedis` 在 `execute_command` 层统一加前缀。
**用到未登记的命令会抛 `UnmappedCommandError`** —— 这是设计如此。
正确做法是去 `KEY_SPEC` 按该命令真实的 key 位置补一条（注意 `_ONE/_ALL/_PAIRS/_TWO`
的语义），**绝不能**为了绕开报错去掉前缀或直连原生客户端。

---

## 5. 测试

- 测试目录**镜像**源码目录：`app/api/v1/endpoints/health.py` → `tests/api/v1/test_health.py`。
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
