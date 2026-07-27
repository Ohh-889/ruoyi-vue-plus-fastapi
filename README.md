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
│   ├── exceptions.py          # 异常 → 状态码/文案 映射表
│   └── operlog/               # 操作日志
├── infra/                     # 技术实现：持有连接、要挂进 lifespan
│   ├── redis.py               # key 自动加前缀的 redis 客户端
│   └── sequence.py            # 业务单号发号器
└── api/
    ├── router.py              # 汇总各版本路由
    ├── deps.py                # 共享依赖（RedisDep）
    ├── exception_handlers.py  # 按映射表构造错误响应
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

业务代码**按限界上下文垂直切分**，一个上下文一个目录，内部再分层。仓库里带了一个可运行的
示例模块 `app/modules/order/`（下单 / 支付 / 取消 / 查询，接真业务时可以整个删掉）：

```
app/modules/order/              # 一个限界上下文
├── README.md                   # 对外入口、领域事件、业务规则在哪
├── domain/                     # 实体、值对象、仓储接口、端口（不 import 任何框架）
├── application/                # 用例（commands / queries）+ 应用层 DTO
├── infrastructure/             # 仓储实现、外部服务适配器
└── api/                        # 路由 + 对外 schema + 异常映射 —— 接口层跟着业务走
```

新增一个模块时，模块外只动两处：`app/api/v1/router.py` 挂路由，`app/main.py` 登记异常映射。

**路由也放在模块内**，全局 `app/api/` 只留真正跨模块的东西（汇总路由、共享依赖、异常处理器、
中间件）和 health 这类无主接口；新增模块时在 `app/api/router.py` 加一行挂载即可。这样一次
需求的改动集中在一个目录里，将来拆服务时能整包搬走。

技术设施分 `core/` 和 `infra/` 两层，**分界是会不会碰 IO**：无 IO 的技术内核（异常映射、
操作日志采集端）放 `core/`，碰 IO、持有连接、要挂进 lifespan 的（redis、发号器，以及以后的
数据库、MQ、对象存储）放 `infra/`。依赖方向只能是 `api → infra → core`，反过来不行。

完整的分层规则、动手的触发时机和明确禁止事项见 `CLAUDE.md`。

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
静默写到没有前缀的地方。正确做法是按该命令真实的 key 位置往 `KEY_SPEC` 补一条。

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

from app.infra.sequence import Period, next_serial, next_value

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

## 异常映射

技术异常统一转成合适的 HTTP 状态码，业务代码不用在每个接口里 try/except。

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
会自动注册。**没登记的异常不会被兜底**，照常往上抛走 FastAPI 默认的 500——静默吞掉未知异常
会把真正的 bug 藏起来。

映射表放在 `core/` 而不是 `api/`，是因为操作日志也要用它算真实状态码（core 不能 import api）。
所以 redis 连不上时，客户端收到 503，审计日志记的也是 503，不会一个 503 一个 500 对不上。

## 开发检查

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

环境变量可参考 `.env.example`，复制为 `.env` 后按需修改。
