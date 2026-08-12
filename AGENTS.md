# AGENTS.md

**这是一个要企业真实使用的项目。** 判断标准不是"能跑"，而是"别人敢在生产环境
依赖它，敢在上面加需求"。任何一处偷懒都会被使用者放大。写之前先想清楚：这段代码三个月后
别人读到时，会不会需要来问你。

这份文件是**每次写代码都要遵守的规则**。规则背后的理由、以及新建目录 / 拆模块 / 加设施时
该怎么判断，在 [`docs/architecture.md`](docs/architecture.md) —— **动架构之前先读它**。

---

## 项目概览

`skroc-fast` —— 基于 FastAPI 的企业级后端服务骨架。

| 项 | 选型 |
| --- | --- |
| Python | 3.12+（`.python-version`） |
| 包管理 | uv（**不要用 pip / poetry**，锁文件是 `uv.lock`） |
| Web | FastAPI + Uvicorn |
| 配置 | pydantic-settings（`app/config.py`） |
| 数据库 | SQLAlchemy 2.x asyncio（`app/infra/db/`） |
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
uv run ruff check app tests               # 提交前必跑
uv run ruff format --check .              # 同上
uv run lint-imports                       # 架构契约
```

**交付前必须自己跑通 `pytest` + `ruff check` + `lint-imports`。** 不要把"你跑一下看看"
留给用户。指的是改完代码那一刻；单独让你提交已有改动时不用再跑一遍（见"协作约定"）。

---

## 架构：必须守住的边界

### 依赖方向向内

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
- 领域层需要外部能力时，**自己定义 `Protocol` 端口**，由基础设施层实现。范例见
  `app/core/operlog/recorder.py` 的 `LogSink`。
- 应用层可以 import 领域层，不能 import 基础设施层的**具体实现**，只能依赖端口。
- 接口层只做三件事：解析/校验入参、调用应用层用例、把结果转成响应。
  **接口层里不允许出现业务判断**（`if user.balance < amount` 这类必须在领域层）。

这条由 `uv run lint-imports` 卡，不靠自觉。被拦下时先读契约上方的注释。

### 业务按限界上下文垂直切分

一个上下文一个目录 `app/modules/<name>/`，路由、schema、持久化都在里面。全局 `app/api/`
只留真正跨模块的东西（汇总路由、`deps.py`、异常处理器、中间件、health）。

模块靠模块根上的 **`manifest.py`** 接进组装根：路由和异常映射都写在那个 `MANIFEST` 里，
`app/api/manifests.py` 扫 `app/modules/*/manifest.py` 自动发现，**新增模块不用改任何中央
文件**。没写 manifest 的模块是静默地什么都不贡献，所以这条由 `tests/test_conventions.py` 卡。

**跨模块只能调对方的用例入口**（普通档 `service.py`、复杂档 `application/`）或领域事件，
**不许** import 对方的 `domain/` / `infrastructure/` / `api/`，也不许复用对方的 schema。
需要直连对方实体时说明边界划错了，先讨论再动手。

### 模块分两档，新模块一律从普通档起步

| 档 | 形状 | 什么时候用 |
| --- | --- | --- |
| 普通档（默认） | `service.py` + `repository.py` + `api/` 平铺 | 技术能力型、CRUD、纯查询。范例 `modules/captcha` |
| 复杂档 | 模块内 `domain/` `application/` `infrastructure/` `api/` 四层 | 有状态机、多条不变量、跨实体规则、要发领域事件。范例 `modules/order` |

判据一句话：**这块有没有业务规则（不变量、状态机、跨实体计算）？** 有就建模，没有就别建。
**给空壳实体写三层胶水是本项目明确反对的。** 升档信号和升/降档做法见
[`docs/architecture.md`](docs/architecture.md)。

### 装配只有两个去处

| 谁会用到 | 写哪 |
| --- | --- |
| 别的模块也要拿 | 模块根 `dependencies.py` |
| 只有本模块的路由用 | `api/deps.py` |

**没有第三个位置**，尤其不要写进 `api/v1/deps.py` —— 装配的是实现不是契约，出 v2 不会有
第二份。`dependencies.py` 也不许 import 本模块的 `api/`。这两条分别由
`tests/test_conventions.py` 和 import-linter 卡。

同一张对象图被 HTTP 和 worker 两条路装配时，抽成只收会话的纯函数放模块根 `wiring.py`，
两边共用（范例 `modules/notification/wiring.py`）。

### 新增技术设施放 `core/` 还是 `infra/`

**判据是会不会碰 IO / 持有连接**，不是"技术 vs 业务"：

| 目录 | 判据 |
| --- | --- |
| `core/` | 无 IO、无连接，import 就能用，单测里随便调 |
| `infra/` | 碰 IO、持有连接、要挂进 lifespan、测试里要换成 fake |

`infra/` 一个设施一个包，`__init__.py` 只导出设施本身，能力走各自的模块路径。一个文件够用
时不建包。**纯技术设施不进 `modules/`。**

### 三种"数据对象"不要混用

| 对象 | 位置 | 职责 |
| --- | --- | --- |
| API Schema | `<ctx>/api/v1/schemas.py` | 对外契约，**改动 = 破坏兼容** |
| 应用层 DTO | `application/dto.py`（普通档就放 `service.py` 旁边） | 用例出入参，与传输协议无关 |
| 领域实体/值对象 | `domain/` | 业务不变量，**不能**为了序列化改结构 |
| ORM 模型 | `infrastructure/models.py` | 表结构，为查询和索引服务 |

字段重复是刻意的。**用例不返回 API Schema**，哪怕现在只有 HTTP 一个入口。转换写在边界上：
请求体的 `to_*()`、响应体的 `from_*()`。

---

## 编码约定

这些不是偏好，是从现有代码里提炼的既定风格，新代码必须一致。

### 注释和文档

**注释写代码里读不出来的东西。**

判据是可恢复性：这条信息，光读代码能不能重新推出来？推得出来就删，推不出来就写。按这条筛，
该写的有六类，"为什么"只是其中一类：

| 写什么 | 例子（都是现有代码里的原句） | 为什么代码里读不出来 |
| --- | --- | --- |
| **为什么这么做** | `# 别追求更准：走索引的 SELECT ... LIMIT 在空扫时几乎零开销。` | 代码只呈现选中的方案，不呈现被否掉的 |
| **一段代码的用途**（高一层的"做什么"） | `# --- 批量删除 ---`、`# 惰性创建，让测试能在第一次使用前换掉它` | 一屏代码的**目的**不等于它的**步骤** |
| **外部数据长什么样** | `# pmessage 是 [类型, 匹配上的频道模式, 真实频道, 数据]，两个都要还原` | 协议的形状不在这个仓库里，代码里只有下标 |
| **契约与前提** | `# 注册这类写入发生在拿到身份之前，租户由用例自己传` | 类型签名表达不了的约束 |
| **雷区** | `# 要早于任何一行日志：配置之前打出来的走标准库默认配置，格式和级别都不对。` | 违反了才炸，读的时候看不出来 |
| **外部来源** | `# 字段名沿用 RuoYi CaptchaVo 的 captchaEnabled / uuid / img` | 移植约束，根本不在代码里 |

**"解释了做什么"本身不是问题，复述才是。** `# 获取用户服务` 写在 `get_user_service` 头上
要删，是因为那行代码已经说了，不是因为它讲的是"做什么"。

- 注释、docstring 用中文（与现有代码一致）。
- 每个模块顶部写模块 docstring：这个模块解决什么问题，有哪些坑。
- 危险的开关必须在代码、配置类、`.env.example` 三处都写清风险（范例：`TRUST_PROXY`）。
- **长度跟着"读不出来的东西有多少"走，不按行数裁。** `infra/db/scoping.py` 里讲 SQLAlchemy
  把闭包变量当绑定参数追踪的那条是三行，一行都不能少；大多数地方半行就够。

**注释就是注释，不是设计文档。** 下面这些一律不要，它们让代码读起来像论证：

- **引用规范文档的位置**（"见 AGENTS.md 装配那节"）。规范会改、会重组，引用会烂掉。
  要说就直接说结论：不写"普通档不建端口（见规范）"，写"只有一个实现，不建接口"。
- **纯装饰性的外部对照**（"hutool 那样一件件 setFont"）。判据是删掉它还写不写得对这段代码：
  写得对就删。RuoYi 的字段名、取值范围、接口形状是移植约束，属于上表最后一类，照写不误。
- **加粗当强调用**。整个文件最多一两处真正的警告。
- **破折号接补充说明**。断成两个句子。
- **"不是 A，而是 B"这类排比**，以及自问自答式的"**为什么 X**：……"。直接陈述事实。
- **为每个决定都论证一遍备选方案**。只有踩过坑、别人会重复踩的才写。

合格线：**把读不出来的部分说清楚，然后闭嘴。**

（这几条约束的是**代码注释**。`docs/` 下的架构文档本来就是论证，不受这节管。）

#### 每个对外可见的名字都要说明用途

上表"契约与前提"那一类落到命名上：模块级常量、类型别名、函数、类、`Annotated[...]` 依赖
别名，**都要有一行说明它是干什么用的**。用途不是实现：写清楚它给谁用、什么时候该选它、
有什么不明显的前提。

```python
# key 的前缀和租户段由客户端自动加，业务侧写裸 key
RedisDep = Annotated[PrefixedRedis, Depends(get_redis_client)]
# 默认 SMS_PROVIDER=log，只把短信写进日志不往外发
SmsSenderDep = Annotated[SmsSender, Depends(get_sms_sender)]
```

函数用 docstring 一句话说清它解决什么问题；参数和返回值靠类型注解表达，不要在 docstring 里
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

判据：**读的人看完这行知不知道"什么时候该用它"。**

### 类型

- **所有函数都要完整类型注解**，包括返回值和 `-> None`。
- 用 3.12 语法：`X | None`、`list[str]`、`StrEnum`、`Protocol`、`dataclass(slots=True)`。
- 需要前向引用时加 `from __future__ import annotations`。
- `Any` 只在与动态库（redis-py 的 `*args`）交界处使用，不许往业务代码里蔓延。

### 错误处理

- **领域异常在 `domain/exceptions.py` 定义，不带 HTTP 语义。** 由接口层统一映射成状态码，
  领域层不该知道 404 是什么。
- 通用映射写在 `core/exceptions.py` 的 `ERROR_MAPPINGS` 一处，`api/exception_handlers.py`
  自动注册。**表放 core 是因为 operlog 也要用它算真实状态码**（core 不能 import api），
  否则审计日志会把 503 记成 500。新增映射只改这张表，别在接口里 try/except。
- **业务模块的领域异常**在自己的 `api/errors.py`（普通档：`exceptions.py`）里声明映射，
  挂进模块根的 `manifest.py`，由 `app/bootstrap.py` 扫出来统一登记 —— core 不能 import
  modules，方向是反的。漏挂的症状是那个异常掉进兜底按 500 返回，而模块自己的测试全绿。
  4xx 走 `logger.info` 不打堆栈：`OrderNotFound` 每天几千次，打堆栈会淹掉真正的故障。
- **对外文案必须是与异常无关的固定句子。** 原始异常带内网地址和端口，只进日志不进响应。
  503 还是 500 看**重试有没有用**：瞬时故障给 503 + `Retry-After`，代码 bug 给 500。
- 失败要**响亮**，不要静默兜底。参考 `UnmappedCommandError`：未登记的 redis 命令直接抛错
  而不是放行，"报错很吵，但错在开发期，不会带到线上"。
- 唯一允许吞异常的地方：**旁路逻辑不能影响主流程**（如操作日志采集失败只记
  `logger.exception`）。吞的时候必须记日志并写明为什么可以吞。

### 日志

**用 structlog，值走字段，不拼进句子。**

```python
import structlog

logger = structlog.get_logger(__name__)

logger.info("令牌已签发", user_id=user.id, client_id=client.id)  # ✓
logger.info("令牌已签发 user_id=%s", user.id)  # ✗
```

拼进句子的值在日志系统里只是一串文本，想按 `user_id` 捞出某个人的全部操作就只能写正则去猜。

- **同一批字段重复出现就先 `bind`**：`log = logger.bind(connection_id=..., user_id=...)`。
  WebSocket 和 SSE 的连接循环是现成范例。
- **字段名用英文蛇形**，值保持原类型（`int` 就是 `int`，别 `str()`）。事件名是中文短句，
  说清发生了什么，不带变量。
- **异常用 `logger.exception(...)` 或 `exc_info=True`**，堆栈两种输出形态下都完整保留。
- **不要自己 `json.dumps` 再塞进消息**：整行本来就是 JSON，套两层的话采集器要解两次。
- 渲染链只在 `app/core/logger.py` 配置，由 `app/bootstrap.py` 的 `configure_process()` 和
  taskqueue worker 两个进程入口各调一次 `setup_logging()`。**新增第三个进程入口时别忘了调**，
  否则那个进程的日志是标准库默认格式。
- 第三方库（uvicorn、SQLAlchemy）的日志会被接进同一条链，不需要也不应该单独配。
- `LOG_LEVEL=DEBUG` 是"我正在排查"的总开关：第三方库从 WARNING 放到 INFO，每条日志再带上
  文件/函数/行号（要走一遍调用栈，所以只在这一档加）。以后再加"排查时才要"的东西，挂到
  `_is_verbose()` 上，不要为它单开一个配置项。
- **SQL 回显只认 `DATABASE_ECHO`，而且走日志级别、不走引擎的 `echo=` 参数。**
  两点都不要改回去：`echo=` 会让 SQLAlchemy 自己再挂一个 stdout handler，每条 SQL 出两遍
  还污染字段；而关着时必须把 `sqlalchemy.engine` 钉在 WARNING，否则它跟着第三方那一档走到
  INFO，`LOG_LEVEL=DEBUG` 就意外变成全量 SQL 回显。

### 全局单例的写法

需要脱离请求上下文使用的资源（定时任务、CLI、消息消费者拿不到 `Request`），按
`app/infra/redis/client.py`、`app/core/operlog/recorder.py` 的既定模式来：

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
`get_x`，不要再包一层只做 `return get_x()` 的转发函数**。`dependency_overrides` 的 key 可以
是任何 callable，`dependency_overrides[get_x]` 本来就能替换；包一层只会多出一个空函数和一条
"它确实转发了"的同义反复测试。

非 HTTP 场景走不了依赖解析，靠 `set_x()` 换实现 —— 这是 `set_x()` 存在的理由，和 `Depends`
那条路无关。新加的资源必须挂进 `app/lifecycle.py` 的 `lifespan` 并注意**关闭顺序**。

### API 版本

- 新增版本：`app/api/v2/`，在 `app/api/router.py` 挂上，**v1 保持不动**。
- 已发布的 v1 契约只做**向后兼容**的修改（加可选字段可以，改字段名/类型/语义不行）。
- 路由前缀由 `settings.api_prefix` 控制，代码里不要硬编码 `/api`。
- 业务模块的版本目录跟着模块走：`app/modules/<ctx>/api/v2/`。某个模块出 v2 不需要建一整套
  全局 v2 骨架，也不影响别的模块。

---

## 必须遵守的既有机制

### 操作日志（`app/core/operlog`）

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

### Redis key 前缀（`app/infra/redis/`）

所有 key 由 `PrefixedRedis`（`client.py`）在 `execute_command` 层统一加前缀。
**用到未登记的命令会抛 `UnmappedCommandError`** —— 这是设计如此。正确做法是去 `keyspec.py`
的 `KEY_SPEC` 按该命令真实的 key 位置补一条（注意 `_ONE/_ALL/_PAIRS/_TWO` 的语义），
**绝不能**为了绕开报错去掉前缀或直连原生客户端。补表不需要动 `client.py` —— 改到它说明这个
命令的 key 位置切片规则表达不了，那时才在 `_map_args` 里加分支（`SCAN` / `EVAL` 就是这么
处理的）。

开了 `TENANT_ENABLED` 之后前缀里还有一段租户号，取自当前租户上下文。**新加 key 时要判断它
属于哪一类**：在"还不知道租户是谁"的时候读写的（会话、验证码、登录失败计数、限流），命名
空间用 `global:` 开头，不跟着租户走；登录之后才用到的业务缓存不加，默认隔离。判错的后果是
读不到自己刚写的东西，而且只在多租户部署上复现。

### 统一响应信封（`app/core/response.py`）

**所有接口返回 `{code, msg, data}`**，成功码固定 `"0000"`：

```python
@router.get("/orders/{serial}", response_model=R[OrderResponse])
async def get_order(serial: str, repo: OrderRepositoryDep) -> R[OrderResponse]:
    return R.ok(OrderResponse.from_view(view))
```

- **必须走 `response_model=R[X]`，不许返回 `JSONResponse`。** 返回 `Response` 实例会让
  FastAPI 跳过 `response_model` 的校验和序列化，文档画的结构和真实返回的东西再没有任何东西
  保证一致，字段改了名 Swagger 照样显示旧的。
- **接口里不许出现 `R.fail`。** 抛领域异常，在模块的 `api/errors.py` 登记映射，由
  `app/api/exception_handlers.py` 统一转 —— 手写 `R.fail` 等于把业务判断写回接口层，而且这条
  错误不会进异常处理器的分级日志。`R.fail` 只有异常处理器能调。
- **HTTP 状态码照常给真实值**（404 就是 404，503 带 `Retry-After`），不搞"一律 200 靠 code
  区分"：那样网关和 APM 的错误率永远是 0，503 的重试语义、限流熔断全部失效。body 的 `code`
  给前端做业务分支，HTTP 状态码给机器，各司其职。
- **业务码默认就是状态码的字符串形式，不要为每个场景编码。** 只有前端**拿到它要走一段特殊
  流程**时才在 `ErrorMapping` 里显式给 `code=Code.X`（令牌过期触发自动续签、强制登出弹框
  —— 一个 401 分不出这两种）。前端拿到它只是弹个 `msg`，那就不需要码。
- 这类跨仓库的流程码集中在 `app/core/codes.py`，**但那不是全局错误码表** —— 一张列着所有
  模块所有错误的表会变成谁都不敢删的文件、把各模块发版绑死。业务错误的对外表现由模块自己
  在 `api/errors.py` 声明。
- **写状态码的地方一律用 `http.HTTPStatus`**，不写字面量、也不自己定义一份常量。
  `ErrorMapping(HTTPStatus.CONFLICT, ...)` 比 `ErrorMapping(409, ...)` 一眼看得懂。它是 int
  子类，`str()` 出来还是 `"409"`，业务码不受影响。例外只有**区间比较**：`if status_code >= 500`
  保持字面量，写成 `>= HTTPStatus.INTERNAL_SERVER_ERROR` 反而看不出这是在分 4xx / 5xx。
- 列表接口用 `R[Page[X]]`，`Page` 的四个字段名（`records/total/current/size`）**对齐前端表格
  组件**，不是命名偏好，改一个字母就是全站故障。
- `Code.SUCCESS` 与前端 `.env` 的 `VITE_SERVICE_SUCCESS_CODE` 是同一份契约，改它要两边一起改。
- **没登记的异常也套信封**（500 + "服务内部错误"），由 `handle_unexpected_error` 兜住。
  套信封藏不住 bug：starlette 的 `ServerErrorMiddleware` 调完处理器仍然会重新抛出异常，
  uvicorn 照常打栈、APM 照常上报。不套的代价出现在最要命的时候：服务真崩了，客户端拿到纯
  文本 `Internal Server Error`，前端拦截器解析不出 code，弹给用户的是"网络异常"。
  `APP_DEBUG=true` 时那一层会绕过处理器直接回 traceback 页面，生产必须关掉。

### 租户隔离与审计填充（`app/infra/db/scoping.py`）

对应 RuoYi 的 `TenantLineInnerInterceptor` 和 `InjectionMetaObjectHandler`，监听器由
`app/lifecycle.py` 的 lifespan 显式装上。

- **继承 `TenantBase`（或 `TenantScoped`）就自动隔离，查询不要再写 `tenant_id ==`。**
  覆盖 select、只选列、`count`、`exists`、join、关系加载和 ORM 的 `update` / `delete`；
  `text()` 原生 SQL 和 Core `insert()` 不覆盖，那两种写法要自己带条件。
- **跨租户查询用 `stmt.execution_options(skip_tenant_filter=True)`**，不要去卸监听器，
  也不要改成原生 SQL 绕过。
- **没有租户上下文时一个条件都不补**（和 RuoYi 在租户 id 为空时忽略整张表一致）。所以登录、
  注册、发码这些拿到身份之前的查询仍然要把租户当参数传；也因此**需要登录的接口必须挂
  `CurrentUserDep`**，漏挂等于这个端点看得见所有租户。
- 审计列 `create_by` / `update_by` / `create_dept` 自动填，取当前操作者上下文，拿不到就留空
  —— 定时任务和脚本写进来的数据本来就没有操作人，不要编一个假 id。
- 上下文由请求入口设（`modules/auth/dependencies.py` 的 `_enter_data_scope`）。脱离请求的
  场景自己用 `tenant_scope()` / `operator_scope()` 开，**不要**用那两个 `set_*` 函数，
  它们不复位。

### 数据权限（`app/infra/db/data_scope.py`）

对应 RuoYi 的 `PlusDataPermissionHandler`。权限码回答"能不能改部门"，回答不了"能不能改**这个**
部门"，后者靠它。整套怎么分层、六种范围各解析成什么，见
[`app/modules/permission/README.md`](app/modules/permission/README.md)。

- **和租户条件相反，它不是自动的。** 要过滤的语句自己在 repository 里标一次
  `apply_data_scope(stmt, _DATA_SCOPE)`，`_DATA_SCOPE` 是模块级常量，声明这张表按哪两列判归属
  （对应 `@DataColumn` 的 `deptName` / `userName`）。全表自动补的话，登录第一步查用户就会被
  这个人自己的数据权限拦住。
- **按主键读写自己那一行的路径不要标**，个人中心靠这一点不受影响。反过来说，**个人中心不许去调
  管理端的用例入口**：那些入口过数据权限，数据范围不是"全部"的人会因此改不了自己的资料。
- **拿部门 / 用户 / 角色 id 说事的写用例，入口要调 `ensure_visible`**（对应
  `checkXxxDataScope`）。排在存在性校验**之后**：判定用的是"过滤完还剩几行"，分不出"不存在"和
  "看不见"，先校验的话一个打错的 id 会报成没权限。
- 改上级部门、改归属这类操作要**对新归属也校验一次**，否则能把自己的部门挂到一个看不见的上级
  下面，凭空开一条通往那棵子树的路。
- 每个用得上它的模块有一份 `tests/modules/<模块>/test_data_scope.py`，新写的查询漏标就靠它兜。

### 实时推送（`app/infra/realtime`）

- **下行信封必须带 `type`**，命名统一 `模块.资源.动作` 三级。`send_to_user` / `send_to_users`
  / `send_to_all` 的 `message_type` 是必填关键字参数。两级命名在模块多起来之后一定撞名，
  撞名的表现是前端把两个模块的消息当成同一种处理。
- **业务类型由各模块自己定**（`app/modules/message/constants.py` 是范例），**不许建全局类型
  表**。协议自己那三个（`system.connection.ready` / `system.connection.closed` /
  `system.message.error`）在 `realtime/constants.py`。
- **上行按 `type` 分发**，加一种能力等于加一个处理器加一行 `dispatcher.register(...)`，传输层
  一行不改。处理器是 controller：解 data、开数据层上下文、调用例、转回执。**业务规则不在
  处理器里**，在用例里 —— 同一个用例 HTTP 也要能调。
- 回执类型由传输层拼成命令类型加 `.result`，处理器不要自己声明第二套形状。
- **用例不写死消息类型。** 用例只知道"投给这些人"，`message_type` 在装配处绑
  （`app/modules/message/dependencies.py` 的 `_publish_direct`）。
- **投递是至多一次的**（Redis Pub/Sub：不存离线消息、不重放、不保证顺序）。必达的通知要先
  落库，再用推送提醒前端刷新。
- 上行处理器只在**启动时**登记（`app/bootstrap.py` 的 `configure_process()`），在请求里登记
  会让它们越积越多。

---

## 测试

- 测试目录**镜像**源码目录：`app/api/v1/endpoints/health.py` → `tests/api/v1/test_health.py`，
  业务模块同理 `app/modules/order/domain/` → `tests/modules/order/domain/`。有用例代码的模块
  必须有镜像测试目录，由 `tests/test_conventions.py` 卡。
- `asyncio_mode = "auto"`，async 测试不用加 `@pytest.mark.asyncio`。
- 用 `tests/conftest.py` 的 `client` / `v1_prefix` fixture；`TestClient` 必须用上下文管理器
  （否则 lifespan 不执行）。
- 单测用 `fakeredis`，不依赖真实 redis 服务。
- 测试名说明**行为**，不是方法名：`test_decorator_returns_the_same_function` 比
  `test_oper_log` 好。断言前空一行分隔 arrange / act / assert。
- **领域层必须是纯单测**：不起 app、不连 IO。做不到说明领域层漏了框架依赖，回去修架构。
- 每个 bug 修复都要有一条会因该 bug 失败的回归测试。
- **加一条架构契约或约定检查之前，先故意写一行违规代码确认它真的 BROKEN。** 一条永远 KEPT
  的契约等于没有契约，而它会让人误以为这块被守着。

---

## 协作约定

- **提交信息用英文 Conventional Commits**：`feat(api): add versioned v1 routing`、
  `test(core): cover redis key mapping`。作用域用模块名。
- 未经要求不要 `git commit` / `git push`。
- **单独让你"提交代码"时，唯一要动脑的是怎么拆 commit**：读 diff 看有没有几件互不相干的事
  该分开。这一步不要跑 `pytest` / `ruff` / `lint-imports` —— 那是写代码那一步的事，全量测试
  一分多钟，用户在等的只是一个 commit。改完代码顺手提交的算同一次交付，检查照跑。
- 改动要**小而完整**：一次提交只做一件事，但那件事要连测试和文档一起做完。
- 改了行为就同步改 `README.md` / `.env.example`；新增配置项必须两处都加（`config.py` 和
  `.env.example`），并写清默认值的理由。
- 新增业务模块必须带 `README.md`（对外入口、业务规则在哪、已知的临时实现和缺口）和
  `manifest.py`（路由和异常映射的登记点）。两条都由 `tests/test_conventions.py` 卡。
- `migrations/` 是生成物，不手改（`.vscode/settings.json` 和 ruff 都已排除）。
- `CLAUDE.md` 是指向本文件的软链，不要在它上面单独改内容。

---

## 明确禁止

- 领域层 import 框架（fastapi / sqlalchemy / redis）。
- 实体同时充当 ORM 模型或 API 响应体。
- 接口层里写业务判断。
- 跨模块直接 import 对方的 `domain/` / `infrastructure/` / `api/`（含 `api/deps.py`、
  `api/labels.py`、`api/v1/schemas`）—— 只走对方的 core 和 `dependencies.py`。
- 在 `dependencies.py` 里 import 本模块的 `api/`（会把它的每个使用者都传递地拖进去）。
- 把装配写到 `dependencies.py` 和 `api/deps.py` 之外的第三个位置。
- 给 `api/deps.py` 里的依赖包一层只做 `return get_x()` 的转发函数。
- 为绕开 `UnmappedCommandError` 而跳过 key 前缀。
- 给查询接口加 `@oper_log`。
- 接口里返回 `JSONResponse`（绕开 `response_model`，让文档和实现分家）。
- 在 endpoint 里写 `R.fail(...)` 而不是抛领域异常。
- 静默吞异常且不记日志。空 `except:` / 裸 `except Exception: pass`。
- 为了"以后可能用到"提前抽象出没有第二个实现的接口 —— YAGNI 优先于对称美。
- 引入 DI 容器（`dependency-injector` 一类）—— 它没有请求 scope，会拆散事务边界。
- 用 `logging.getLogger()`，或者把值拼进日志消息而不是用 structlog 的字段。
- 同一张对象图在 HTTP 和 worker 两条路各装配一遍，而不抽 `wiring.py`。
- 加一条 `import-linter` 契约或约定检查却不先写一行违规代码验证它会 BROKEN。
- 建一张全局的实时消息类型表，或者把某个模块的 `type` 常量放进 `core/` / `infra/`。
- 新建业务模块却不写 `README.md` 或 `manifest.py`。
