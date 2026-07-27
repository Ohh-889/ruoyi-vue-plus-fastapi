# skroc-fast

基于 FastAPI 和 uv 的 Python API 项目。

## 环境要求

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)

## 本地运行

```bash
uv sync
uv run uvicorn app.main:app --reload
```

服务启动后可访问：

- API v1: http://127.0.0.1:8000/api/v1/
- Swagger: http://127.0.0.1:8000/docs
- 健康检查: http://127.0.0.1:8000/api/v1/health

## 目录结构

接口按版本划分，新增版本时在 `app/api/` 下新建 `v2/`，并在 `app/api/router.py` 中挂载即可，v1 保持不变。

```
app/
├── main.py                    # 应用入口，挂载 API_PREFIX
├── config.py                  # 配置（含 api_prefix，默认 /api）
├── core/                      # 技术内核：无 IO、无外部连接
│   ├── exceptions.py          # 异常 → 状态码/业务码/文案 映射表
│   ├── codes.py               # 与前端约定的协议码（成功码、登出/续签流程码）
│   ├── response.py            # 统一响应信封 R[T]
│   ├── pagination.py          # 分页入参 PageQuery / 出参 Page[T]
│   └── operlog/               # 操作日志
├── infra/                     # 技术实现：持有连接、要挂进 lifespan
│   └── redis/                 # redis 设施：客户端 + 建在它上面的能力
│       ├── client.py          # key 自动加前缀的 redis 客户端
│       ├── keyspec.py         # 每个命令的 key 长在第几个参数上
│       ├── codec.py           # 哪些类型可以进 JSON 缓存
│       └── sequence.py        # 业务单号发号器
└── api/
    ├── router.py              # 汇总各版本路由
    ├── deps.py                # 共享依赖（RedisDep）
    ├── exception_handlers.py  # 按映射表构造统一信封的错误响应
    └── v1/
        ├── router.py          # 汇总 v1 各模块路由
        └── endpoints/         # 不属于任何业务上下文的接口
            ├── general.py     # GET /api/v1/
            └── health.py      # GET /api/v1/health

tests/                         # 目录结构与 app/ 一一对应
├── conftest.py                # client / v1_prefix fixture
├── core/
├── infra/
└── api/v1/
```

### 业务模块放哪

业务代码**按限界上下文垂直切分**，一个上下文一个目录。**模块内部分几层看复杂度，分两档，
新模块默认走普通档**——分层是控制复杂度的工具，给一个只有几十行规则的模块建四层目录，
最后每个目录里躺着一个文件，阅读成本反而更高。

**普通档（默认）：模块内平铺。** 适用于技术能力型模块、配置字典 CRUD、纯查询报表。
现成范例 `app/modules/captcha/`（图形验证码，见下文）：

```
app/modules/captcha/
├── README.md          # 对外入口、业务规则在哪、已知缺口
├── router.py          # 接口层：解析入参 → 调 service → 转响应（不含业务 if）
├── schemas.py         # 接口层：对外契约
├── service.py         # 应用层：用例编排 + 本模块全部业务规则
├── repository.py      # 基础设施层：持久化，key 规范和 TTL 都收在这里
├── generator.py       # 基础设施层：模块特有的能力，一个能力一个文件
├── dependencies.py    # 装配：接口 ← 实现，全模块唯一一处
├── constants.py       # 不需要配置化的常量
└── exceptions.py      # 业务异常 + 它们的 HTTP 映射
```

平铺**不等于不分层**，只是层不落成目录，职责对应关系一点没变。

**复杂档：模块内分四层。** 适用于有状态机、多条不变量、要发领域事件的核心业务。
现成范例 `app/modules/order/`（下单 / 支付 / 取消 / 查询，接真业务时可以整个删掉）：

```
app/modules/order/              # 一个限界上下文
├── README.md                   # 对外入口、领域事件、业务规则在哪
├── domain/                     # 实体、值对象、仓储接口、端口（不 import 任何框架）
├── application/                # 用例（commands / queries）+ 应用层 DTO
├── infrastructure/             # 仓储实现、外部服务适配器
└── api/                        # 路由 + 对外 schema + 异常映射 —— 接口层跟着业务走
```

**升档信号**（出现任意两条就动手）：业务规则超过 3 条 / 出现状态机 / 要发领域事件 /
同一个位置出现第二个真实实现 / 想脱离 IO 单测规则但查库和判断已经缠在一起。
升档是移动 + 重命名，不是重写；**降档同样允许**。完整判据见 `CLAUDE.md` 2.3。

新增一个模块时，模块外只动两处：`app/api/v1/router.py` 挂路由，`app/main.py` 登记异常映射。

**路由也放在模块内**，全局 `app/api/` 只留真正跨模块的东西（汇总路由、共享依赖、异常处理器、
中间件）和 health 这类无主接口；新增模块时在 `app/api/router.py` 加一行挂载即可。这样一次
需求的改动集中在一个目录里，将来拆服务时能整包搬走。

### 依赖注入

用 FastAPI 自带的 `Depends`，装配集中在每个模块的 `dependencies.py`（复杂档：`api/v1/deps.py`），
**不引入 `dependency-injector` 这类 DI 容器**：

```python
CaptchaServiceDep = Annotated[CaptchaService, Depends(get_captcha_service)]


async def get_captcha_code(service: CaptchaServiceDep) -> R[CaptchaResponse]: ...
```

不是"不需要依赖注入"——服务本身就是构造函数注入，`Depends` 也是个带请求级缓存的容器。
不上第三方容器是因为它的收益（深依赖图自动接线、多进程入口共用同一套装配）目前一条都用不上，
而代价是实打实的：每个端点要 `@inject`、每个模块要登记进 wiring 列表，**这两样漏了都不报错**。

**这个决定可以安全推迟**：`Annotated[X, Depends(...)]` 是隔离带，将来换容器时端点签名一行不动。
触发条件（某个 service 依赖 4+ 对象、或出现 worker/CLI 第二个进程入口）写在 `CLAUDE.md` 2.5。

技术设施分 `core/` 和 `infra/` 两层，**分界是会不会碰 IO**：无 IO 的技术内核（异常映射、
操作日志采集端）放 `core/`，碰 IO、持有连接、要挂进 lifespan 的（redis、发号器，以及以后的
数据库、MQ、对象存储）放 `infra/`。依赖方向只能是 `api → infra → core`，反过来不行。

`infra/` 里**一个设施一个子包**：`client.py` 是设施本身，建在它上面的能力各占一个模块
（`redis/sequence.py`，以后的 `redis/lock.py`），`__init__.py` 只导出设施本身。
能力按实现技术归包，是因为它们本来就是适配器——领域层只认自己 `domain/ports.py` 里的
Protocol，从不 import 它们。只有一个文件的设施先平铺成 `infra/<设施>.py`，长出第二个再建包。

完整的分层规则、动手的触发时机和明确禁止事项见 `CLAUDE.md`。

## 统一响应

所有接口返回同一个信封，成功码固定 `"0000"`：

```json
{ "code": "0000", "msg": "ok", "data": { "serial": "ORD20250727000001" } }
```

```python
from app.core.response import R


@router.get("/orders/{serial}", response_model=R[OrderResponse])
async def get_order(serial: str, repo: OrderRepositoryDep) -> R[OrderResponse]:
    return R.ok(OrderResponse.from_view(view))
```

**必须走 `response_model=R[X]`，不要返回 `JSONResponse`。** 返回 `Response` 实例会让 FastAPI
**跳过** `response_model` 的校验和序列化，Swagger 上画的结构就只是一张手绘图 —— 字段改了名、
少了一个，文档照样显示旧的，没有任何机制拦得住。走 `response_model` 则文档就是实现，
每个 `R[X]` 在 OpenAPI 里都是一个独立且真实的 schema。

**接口里不要写 `R.fail`。** 抛领域异常，在模块的 `api/errors.py` 登记映射，异常处理器统一转换
（见下面「异常映射」）。手写 `R.fail` 会把业务判断带回接口层，而且这条错误不会进分级日志。

### 分页

列表接口用 `R[Page[X]]`，字段名对齐前端表格组件（`records` / `total` / `current` / `size`）：

```python
from app.core.pagination import Page, PageQuery


@router.get("/orders", response_model=R[Page[OrderResponse]])
async def list_orders(query: Annotated[PageQuery, Query()]) -> R[Page[OrderResponse]]:
    records, total = await queries.list_orders(offset=query.offset, limit=query.size)
    return R.ok(Page.of([OrderResponse.from_view(v) for v in records], total=total, query=query))
```

`PageQuery.size` 上限 100。要一次拿全量数据请写专门的导出接口（流式返回），不要调大它 ——
一个 `size=1000000` 就能让数据库和内存一起躺下。

### 和前端的契约

配套前端 skyroc-admin 用 `String(res.data.code) === VITE_SERVICE_SUCCESS_CODE` 判断成败。
`Code.SUCCESS`（`app/core/codes.py`）和前端 `.env` 的 `VITE_SERVICE_SUCCESS_CODE`
是同一份契约，改一边就要改另一边。

**错误响应给真实的 HTTP 状态码**（404 就是 404，503 带 `Retry-After`），不做"一律 200 靠 code
区分"—— 那样网关和 APM 看到的错误率永远是 0，503 的重试语义、限流熔断全部失效。body 里的
`code` 给前端做业务分支，HTTP 状态码给机器。

> soybean 系前端默认只在 HTTP 2xx 时才走 `isBackendSuccess` / `onBackendFail`，非 2xx 会掉进
> `onError` 并显示 axios 的英文报错。用真实状态码时，前端 `src/service/request/error.ts` 的
> `handleError` 要补上：`error.response?.data?.code` 存在时按后端信封处理（取 `msg`、按码走
> 登出/续签流程），而不是只在 `error.code === BACKEND_ERROR_CODE` 时才取。

## 操作日志

给会改变状态的接口自动记录"谁在什么时候干了什么"：操作人、IP、入参、返回值、耗时、异常。

```python
from fastapi import APIRouter

from app.core.operlog import BusinessType, OperLogRoute, oper_log

router = APIRouter(route_class=OperLogRoute)


@router.post("/users")
@oper_log("用户管理", business_type=BusinessType.INSERT, exclude_params=["nickname"])
async def create_user(payload: UserCreate) -> UserOut: ...
```

两个必须做的动作：router 声明 `route_class=OperLogRoute`，接口标 `@oper_log`。
**`route_class` 不会从父路由继承**，每个定义 endpoint 的 router 都要自己声明。

约定与注意事项：

- **只标增删改、导入导出、授权**。查询接口标了会让日志表几天就撑爆，且没有审计价值。
- `password` / `token` / `secret` 一类字段按子串自动脱敏，业务字段用 `exclude_params` 补充。
- 只记录能解析成键值对的 body（JSON、表单）。文件上传和超过 64KB 的 body 直接跳过——认不出
  结构就没法按 key 脱敏，宁可不记也不能原样落库。
- 单字段超过 3800 字符会截断；返回值太大的接口建议加 `save_response=False`。
- 日志写入是后台协程批量做的，不阻塞请求；队列满了丢日志并告警，不会拖垮业务。
- 默认输出结构化 JSON 到 `app.operlog` logger。接数据库后实现一个 `LogSink` 替换即可，
  采集层不用改。

`OPER_LOG_TRUST_PROXY` 控制是否从 `X-Forwarded-For` 取 IP。该头客户端可伪造，只有确认前面
挂了会覆写它的可信代理时才开——审计日志里一个能被伪造的 IP 比没有 IP 更糟。

## Redis

所有 key 由 `PrefixedRedis` 在 `execute_command` 一层统一加前缀（`REDIS_PREFIX`，默认 `skroc`），
业务代码不用手拼前缀，`pipeline`、Lua 脚本、`lock()`、`scan` 都覆盖到了。

```python
from app.api.deps import RedisDep  # 接口里用依赖
from app.infra.redis import get_redis_client  # 定时任务 / CLI 里用单例
```

**用到未在 `KEY_SPEC` 登记的命令会抛 `UnmappedCommandError`**，这是设计如此——放行会把 key
静默写到没有前缀的地方。正确做法是按该命令真实的 key 位置往 `redis/keyspec.py` 的 `KEY_SPEC`
补一条，不需要动 `client.py`。

### JSON 存取

redis 只认 str/bytes/int，存结构化数据用这三个方法，不必每次手写 `json.dumps`：

```python
await redis.set_json("user:1", user, ex=300)  # dict / list / pydantic 模型都行
await redis.get_json("user:1")  # -> dict，key 不存在返回 default
await redis.get_model("user:1", User)  # -> User | None，顺带校验缓存结构
```

`datetime` / `date` / `Decimal` / `UUID` / `Enum` / `set` 会自动转换（`Decimal` 转字符串
而不是 float，金额不丢精度）。**没覆盖的类型直接抛 `TypeError`**，不做 `str()` 兜底——
那样存进去的是不可逆的字符串，取出来才发现就晚了。

没有做成"所有 set/get 自动 JSON"的全局 codec：那样每个值都变成 JSON 字符串，`INCR`、位操作、
以及别的语言读同一个 redis 时都会别扭。显式调 `set_json` 让"这个 key 存的是 JSON"在调用处可见。

### 按模式批量删

```python
await redis.delete_by_pattern("user:123:*")  # 返回删除数量
```

用 SCAN 分批 UNLINK，不用 `KEYS`（阻塞 redis 单线程）也不用 `DEL`（同步释放内存）。
会反复扫到一轮删不动为止——SCAN 只保证"全程存在的 key 一定被返回"，边删边扫会跳过 key。

pattern 自动带前缀，扫不到别的项目的 key。**pattern 要收窄到具体命名空间**，要清空整个前缀
请直接换 redis db。

## 业务单号

生成 `ORD20250727000001` 这类打印在合同、订单、工单上的编号：格式固定、位数对齐、能排序、
按周期归零。**不是主键生成器**，主键请用数据库自增或雪花 ID。

```python
from datetime import timedelta

from app.infra.redis.sequence import Period, next_serial, next_value

await next_serial("ORD")  # ORD20250727000001
await next_serial("CT", period=Period.MONTH)  # CT202507000001
await next_serial("IV", period=Period.YEAR, width=8)  # IV202500000001
await next_serial("PAY", period=Period.SECOND, width=3)  # PAY20250727153042001
await next_serial("ORD", include_prefix=False)  # 20250727000001

await next_value("quota:user:1", ttl=timedelta(days=1))  # 1, 2, 3… 也可以当限额计数用
```

实现是 redis `INCR`，周期串直接进 key（`seq:ORD20250727`），跨周期天然从 1 重新开始，
不需要定时任务清零。`INCR` 和设置过期时间在一条 Lua 脚本里完成，进程中途挂掉不会留下
永不过期的计数器。

- **不做批量预取**（RuoYi 用的 Redisson `RIdGenerator` 那种）。预取能省一次往返，代价是
  重启时预留区间内没发完的号作废、单号成段跳空——发票合同不接受跳号，而发号不是热点路径。
- **TTL 按"离本周期结束还有多久"算，且只在计数器创建时设置**，不是固定 1 天 + 每次发号续期。
  滑动过期把正确性建立在"一直有流量"上；按周期剩余时间算与流量无关，计数器一定活到周期结束。
- **`width` 只影响观感，超出时序号自然变长而不报错**，同时记一条 warning 提醒定长解析的下游。
  按业务峰值的十倍选 width。
- `include_prefix=False` 只是不显示前缀，计数器仍按前缀分开；但不同业务会发出看起来一样的
  单号，**只在单一业务线内用**。
- 日期取应用所在时区的本地时间，**多节点部署时各节点时区必须一致**。
- 不支持"指定时间发号"：补历史数据时那天的计数器早过期了，会从 1 重发出重复单号。

领域层不要直接 import 它——定义一个端口，在 `infrastructure/` 里包一层（范例见
`app/modules/order/infrastructure/serials.py`），换成数据库序列时只改那一个文件。

## 图形验证码

`GET /api/v1/auth/code` 出一张验证码（对标 RuoYi 的 `CaptchaController.getCode()`）：

```json
{ "code": "0000", "msg": "ok",
  "data": { "captcha_enabled": true, "uuid": "9f2c…", "img": "iVBORw0KGgo…" } }
```

`img` 是 PNG 的 base64，**不带** `data:image/png;base64,` 前缀，前端自己拼；`uuid` 登录时
原样带回来。关闭验证码时 `captcha_enabled` 为 `false`、另外两个字段是 `null`，接口不出图也
不写 redis。

| 配置项 | 默认 | 说明 |
| --- | --- | --- |
| `CAPTCHA_ENABLED` | `true` | 关掉等于登录失去唯一的机器人防线，只在内网/本地开发时关 |
| `CAPTCHA_TYPE` | `char` | `char` 字符验证码 / `math` 算术验证码（图上是 `3+5=?`，答案填 8） |
| `CAPTCHA_CHAR_LENGTH` | `4` | 字符验证码位数 |
| `CAPTCHA_NUMBER_LENGTH` | `1` | 算术验证码每个操作数的位数，给人心算别调大 |
| `CAPTCHA_EXPIRE_MINUTES` | `2` | 有效期，对齐 RuoYi 的 `CAPTCHA_EXPIRATION` |

**校验没有独立接口**：答案由登录用例内部调 `CaptchaService.verify()` 消费——单开一个校验
接口等于给攻击者一个不用账号密码就能无限试答案的靶子。答案取出即作废（`GETDEL`），
答错也一样，必须换一张新图。

**这个接口还没有限流**，而 RuoYi 在它上面挂了 `@RateLimiter(60s / 10 次 / IP)`：画图是
CPU 活（约 1ms/张），接上限流设施后要补。细节见 `app/modules/captcha/README.md`。

## 异常映射

技术异常统一转成合适的 HTTP 状态码 + 统一信封，业务代码不用在每个接口里 try/except。

```
HTTP/1.1 503 Service Unavailable
Retry-After: 5

{ "code": "503", "msg": "服务暂时不可用，请稍后再试", "data": null }
```

| 异常 | 状态码 | 对外文案 | Retry-After |
| --- | --- | --- | --- |
| `LockError`（抢锁失败） | 503 | 业务处理中，请稍后再试 | 1 |
| `ConnectionError`（redis 连不上，含认证失败） | 503 | 服务暂时不可用，请稍后再试 | 5 |
| `TimeoutError` | 503 | 服务暂时不可用，请稍后再试 | 5 |
| 其他 `RedisError`（WRONGTYPE、参数非法…） | 500 | 服务内部错误 | 无 |

503 和 500 的分界是**重试有没有用**：连不上、抢不到锁是瞬时状态，值得重试并给 `Retry-After`；
`WRONGTYPE` 这种是代码写错了，让客户端重试只会放大压力。

**响应体永远是固定文案，不带原始异常信息。** redis 的报错会带上内网地址和端口
（实测 `Error connecting to redis-master.internal:6379.`），泄漏出去等于免费提供内网拓扑。
完整异常带堆栈写进 `app.api.exception_handlers` logger。

新增映射改 `app/core/exceptions.py` 的 `ERROR_MAPPINGS` 一处即可，`register_exception_handlers`
会自动注册。**没登记的异常不会被兜底**，照常往上抛走 FastAPI 默认的 500（也就没有信封）——
静默把未知异常转成一个漂亮的 500 信封，等于把真正的 bug 藏进正常响应里。

映射表放在 `core/` 而不是 `api/`，是因为操作日志也要用它算真实状态码（core 不能 import api）。
所以 redis 连不上时，客户端收到 503，审计日志记的也是 503，不会一个 503 一个 500 对不上。

### 业务码

信封里的 `code` **默认就是 HTTP 状态码的字符串形式**（`"404"`、`"503"`）。只有**前端要按码走
特殊流程**时才在 `ErrorMapping` 里显式指定 —— 一个 401 分不出"自动续签一下就能过"和"必须
重新登录"，而前端这两条路差别很大：

```python
from app.core.codes import Code

ErrorMapping(401, "登录已过期", code=Code.TOKEN_EXPIRED)  # 前端据此刷新令牌并重放请求
```

这类**跨仓库的流程码**集中登记在 `app/core/codes.py`（前端 `.env` 按值配了分支，那份配置不在
本仓库里），并有测试盯着不许被业务错误重号 —— 某天有人给"库存不足"编了个 `9999`，症状是用户
下单失败后莫名被登出，查起来能耗掉一天。

**这里刻意不做 RuoYi 那种全局错误码表。** 按限界上下文切分的项目里，一张列着所有模块所有错误
的表会变成所有人都要改、谁都不敢删的文件，还会把各模块的发版绑死（和不把路由集中放
`endpoints/` 是同一条理由）。业务错误的对外表现由模块自己在 `api/errors.py` 声明。
**新增业务码前先问：前端拿到它会做什么？** 答案是"弹个 msg"就不需要码，保持 HTTP 状态码即可。

HTTP 状态码常量也不用自己写一份，标准库的 `http.HTTPStatus` 就是。

### 框架自己产生的响应

`HTTPException`（404 路由不存在、405 方法不对、业务手抛的 403）和入参校验失败（422）也套同一个
信封 —— 漏掉这两个，前端就会在最常走的两条错误路径上拿到另一种形状。

校验失败的字段级错误放在 `data` 里，前端可以直接标红：

```json
{
  "code": "422",
  "msg": "参数校验失败",
  "data": [{ "field": "body.lines.0.unit_price", "msg": "Input should be greater than 0", "type": "greater_than" }]
}
```

只取 `field` / `msg` / `type`，**不带 pydantic 原始错误里的 `input`** —— 那是用户提交的原值，
请求体里躺着 password 时会被原样回显给客户端和前端日志。

## 开发检查

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

环境变量可参考 `.env.example`，复制为 `.env` 后按需修改。
