# skroc-fast 开发与部署参考

[返回首页](../README.md) · [首次启动](../README.md#快速启动) · [架构决策](architecture.md)

下文的命令以仓库根目录为工作目录。默认配置参见 [环境模板](../.env.example)。
模块说明和示例以当前版本的 [OpenAPI](http://127.0.0.1:8000/docs) 及模块下的 README 为准。

## 运行与日志

### 日志怎么写

日志走 structlog，**值是字段，不拼进句子**：

```python
import structlog

logger = structlog.get_logger(__name__)

logger.info("令牌已签发", user_id=user.id, client_id=client.id)
```

拼进句子的值到了日志系统里就只是一串文本，想按 `user_id` 捞出某个人的全部操作只能写正则去猜。
同一批字段重复出现时先 `bind` 一次：

```python
log = logger.bind(connection_id=connection.id, user_id=principal.user_id)
log.info("WebSocket 已连接", tenant_id=principal.tenant_id)
log.info("WebSocket 已断开", local_connection_count=await registry.connection_count())
```

`LOG_JSON=false`（默认）输出给人看的彩色单行，`LOG_JSON=true` 输出一行 JSON 给采集器，
**生产应该打开**。两种形态共用一条渲染链，uvicorn、SQLAlchemy 这些只认标准库的第三方库
也会被接进来，输出里不会出现第二种形状。

异常一律用 `logger.exception(...)` 或 `exc_info=True`，堆栈在两种形态下都完整保留。

### 日志级别

本项目 `app.*` 的日志级别由 `LOG_LEVEL` 控制，默认 `INFO`。排查问题时开到最低：

```bash
LOG_LEVEL=DEBUG uv run uvicorn app.main:app --reload
```

**`uvicorn --log-level debug` 管不到业务日志** —— 它只配 `uvicorn.*` 那几个 logger。

`LOG_LEVEL=DEBUG` 等于宣告"我正在排查"，另外两件事跟着变：

- **第三方库从 WARNING 放到 INFO** —— redis 重连、httpx 请求这类线索平时会淹掉业务日志，
  排查时正需要。不放到 DEBUG：asyncio 和连接池那一档是纯噪音。
- **每条日志带上调用点**（`filename` / `func_name` / `lineno`），看到一行就能跳到现场。
  它要走一遍调用栈，所以只在这一档加。

```json
{"event": "样例业务日志", "user_id": 7, "level": "info", "logger": "app.smoke",
 "lineno": 6, "func_name": "handle", "filename": "service.py", ...}
```

DEBUG 还会打出 WebSocket 心跳、跳过自己的 redis 回环消息这类每条连接每几十秒一次的细节，
**只在本地用**：生产开着会把真正的故障淹掉。

**SQL 始终是独立开关**：`DATABASE_ECHO=true`（会把明文参数写进日志，同样只在本地用）。
`LOG_LEVEL=DEBUG` 不会顺带打开它 —— `sqlalchemy.engine` 平时被钉在 WARNING，否则它会跟着
第三方那一档走到 INFO，而 SQLAlchemy 正是按 INFO 打语句的。

打开之后 SQL 走的是同一条渲染链，**带 `request_id`**，可以按一次请求把它执行过的语句全捞出来：

```json
{"event": "SELECT sys_user.user_id ...", "logger": "sqlalchemy.engine.Engine",
 "request_id": "bc6fd87e4a494a55bc4f52be7fdcdce5", "level": "info", ...}
```

> 引擎那边故意不传 `echo=`：它会让 SQLAlchemy 自己再挂一个写 stdout 的 handler，于是每条
> SQL 出两遍（一遍我们的格式一遍它的），而且它先格式化那条记录，`asctime` / `message` 会被
> 我们的 `ExtraAdder` 捡成字段。开关改成只调日志级别，这两个问题一起没了。

### 请求 id

每条日志都带一个 `request_id`，同一次请求打的所有日志用它串起来：

```json
{"method": "GET", "path": "/api/v1/nope", "client_ip": "127.0.0.1", "query": {"pageNum": "2"}, "event": "请求开始", "request_id": "1f7fe2146b704fe5a40be03e78cc14ee", "level": "info", "logger": "app.api.middleware", "timestamp": "2026-08-09T22:54:46.668012"}
{"method": "GET", "path": "/api/v1/nope", "status_code": 404, "reason": "Not Found", "event": "请求被拒绝", "request_id": "1f7fe2146b704fe5a40be03e78cc14ee", "level": "info", "logger": "app.api.exception_handlers", "timestamp": "2026-08-09T22:54:46.671178"}
{"method": "GET", "path": "/api/v1/nope", "status_code": 404, "duration_ms": 3, "client_ip": "127.0.0.1", "query": {"pageNum": "2"}, "event": "请求完成", "request_id": "1f7fe2146b704fe5a40be03e78cc14ee", "level": "info", "logger": "app.api.middleware", "timestamp": "2026-08-09T22:54:46.671346"}
{"event": "通知任务 relay 已停止", "request_id": "-", "level": "info", "logger": "app.core.taskqueue.relay", "timestamp": "2026-08-09T22:54:47.883587"}
```

前三行是同一次请求：访问日志的一头一尾，中间夹着异常处理器那行。`-` 表示这行不属于任何请求
（启动期、后台任务）。

同一个 id 会跟着 `X-Request-ID` 响应头回到调用方，**报障时让用户把它贴过来，直接就能在日志里
定位到那一次请求**。服务真崩了的那条 500 响应也带着它。

入站的 `X-Request-ID` 默认不认，每次请求自己发一个新的。开了 `TRUST_PROXY` 才沿用网关发的那个，
好让多个服务的日志串成一条链；形状不合法的（带换行、超长）照样丢掉重发 —— 这个值会被原样写进
每一行日志，放行换行符等于让调用方伪造日志行。

脱离请求的代码（定时任务、CLI、消息消费者）不需要做任何事，拿到的就是 `-`。

### 访问日志

每个 HTTP 请求出两行，就是上面示例里的第一行和第三行：

| | 字段 |
| --- | --- |
| `请求开始` | `method` `path` `client_ip` `query`，`timestamp` 是请求到达的时刻 |
| `请求完成` | 上面那些再加 `status_code` `duration_ms` |

两行靠 `request_id` 配对。**开始那行不是冗余**：进程被 kill、请求打满超时、端点卡在某个
`await` 上不返回时，完成那行永远不会出现，只有开始那行能证明这次请求到过服务端。

`ACCESS_LOG_ENABLED=false` 可以关掉（网关已经在记同样的东西时）。

它覆盖的是操作日志覆盖不到的那一半 —— `@oper_log` 只标增删改，查询接口一条记录都不留，
"这个列表接口今天被谁按什么条件查过、慢不慢"没有别的地方能回答。

耗时超过 `ACCESS_LOG_SLOW_MS`（默认 1000）或状态码 5xx 的那行升到 `warning`，按级别过滤
就能把问题请求捞出来。SSE 不参与这个判定：它的耗时是连接活了多久，算进去每次断开都会报一次。

**只记元数据，不读 body。** 请求体的采集在操作日志那一侧（`@oper_log` 知道哪些字段要按业务
规则排除）；响应体根本不能在中间件里读，缓冲整个 body 遇上 SSE 就是一直等到连接关闭。

uvicorn 自带的访问日志是同一件事的弱化版（没有耗时、没有请求 id），已经在 `core/logger.py`
里压到 WARNING 关掉，两边同时开会让每个请求出三行。访问日志的开关只有 `ACCESS_LOG_ENABLED`。

### 请求体大小

`MAX_REQUEST_BODY_SIZE`（默认 `64MiB`）是全局上限，超了直接 413 加统一信封。`BodySizeLimitMiddleware`
包住 ASGI 的 `receive` **边收边数**，不是只看 `Content-Length` —— 那个头是客户端声明的，
`Transfer-Encoding: chunked` 压根没有它。声明了的走快速路径，第一个字节都不用读。

要自己包是因为 Python 这边没有现成的：starlette 的 `max_part_size`（1MB）只管普通表单字段，
文件那一路直接写进 `SpooledTemporaryFile`，一个字节的上限都没有，而且 FastAPI 调
`request.form()` 时不透传参数，配都配不进去。（Java 那边对应 `spring.servlet.multipart.max-request-size`，
由容器的解析器代劳。）

两个边界要知道：

- **省的是磁盘和内存，不是带宽。** 拒绝发生在 ASGI 层，数据已经过了网卡。让大请求根本不进
  机器的只有反代 —— nginx 的 `client_max_body_size` 默认才 1MB，部署时和这个值一起调。
- **端点不读请求体时拦不住**（`receive` 一次都不会被调）。没人读的 body 不进内存也不落磁盘，
  uvicorn 收完就丢，所以无害。

各上传接口自己的上限（`OSS_MAX_UPLOAD_SIZE`、`EXCEL_IMPORT_MAX_SIZE`）不受影响，那些是业务约束，
给的是"文件太大请拆分"这类具体文案。**全局上限必须大于每一个单项上限**，小了的话那些配置会
静默失效 —— 这条在启动时直接报错拦住，不留到线上。

## 容器部署

`Dockerfile` + `docker-compose.yml` 是一套单机部署：MySQL、Redis、MinIO、迁移、API、后台
worker、Nginx 全在一台机器上。宿主机推荐 **Ubuntu 22.04 / 24.04 LTS，x86_64**，除 Docker
之外，如需自动生成首次配置，还需要在宿主机安装 uv。

Compose 为应用镜像指定 `linux/amd64`。ARM 主机需要能运行该架构镜像的模拟环境。

```bash
uv run python -m scripts.init_env  # 首次使用时运行，已有配置请跳过
docker compose up -d --build --wait api nginx
docker compose exec api python -m scripts.init_admin  # 仅限待激活的预置管理员
docker compose logs -f api
```

上面的命令只启动 API、代理和必要依赖。需要对象存储时加上 `minio`。启用通知前检查
[通知说明](../app/modules/notification/README.md)，在 `.env` 设置 `NOTIFY_ENABLED=true`，
再执行 `docker compose up -d --build api worker`。新配置的 [Swagger](http://127.0.0.1:8080/docs)
和 [健康检查](http://127.0.0.1:8080/api/v1/health) 由 Nginx 代理。本仓库没有前端，访问
`/` 需要另行提供 `dist/`。

### 三个进程，一个镜像

`api` / `worker` / `migrate` 用的是同一个镜像，只换 `command`：

| 服务 | 命令 | 说明 |
| --- | --- | --- |
| `api` | `uvicorn app.main:app` | HTTP 入口 |
| `worker` | `taskiq worker app.core.taskqueue.worker:broker` | `NOTIFY_ENABLED=true` 时必须起 |
| `migrate` | `alembic upgrade head` | 一次性容器，跑完退出，`api` 等它成功才起 |

**迁移不要塞进 `api` 的启动命令。** api 一起两个副本就是两个进程同时 `upgrade head`，alembic
没有锁。

**`worker` 不起的症状是没有症状**：接口正常返回、日志没有报错，扇出的任务躺在 Redis Stream
里没人领，只是通知永远不到达。

### 部署前必须确认的几项

| 配置 | 值 | 不改的后果 |
| --- | --- | --- |
| `APP_DEBUG` | `false` | starlette 会绕过异常处理器直接回 traceback 页面 |
| `LOG_JSON` | `true` | 结构化字段退化成一行文本，只能写正则去查 |
| `API_CRYPTO_PRIVATE_KEY` | 环境变量注入 | 登录接口标了 `@api_encrypt`，留空应用起不来 |
| `SMS_PROVIDER` | 真实服务商 | `log` 通道把验证码明文写进日志 |
| `TENANT_ENABLED` | 装数据前定死 | 两个方向都不能改回去，见"多租户"一节 |
| `TRUST_PROXY` | 走反代就 `true` | 关着时审计日志记的是 nginx 容器的内网 IP |
| `USER_IMPORT_DEFAULT_PASSWORD` | 留空并核对租户参数 `sys.user.initPassword` | 非空时导入的账号共用一个密码 |

`keys/` 目录在 `.gitignore` 和 `.dockerignore` 里，**RSA 私钥不进镜像**，靠
`API_CRYPTO_PRIVATE_KEY` 注入（PEM 换行写成 `\n`）。镜像会被推到 registry，谁能 pull 谁就
拿到里面的东西。

### 时区

镜像里装了 tzdata 并设了 `TZ=Asia/Shanghai`。`python:3.12-slim` 默认是 UTC 且不带时区库，
只设 `TZ` 是不生效的，症状是日志和审计时间统一差 8 小时。**多节点部署时各节点必须一致**。

### Nginx

配置在 `docker/nginx/conf.d/default.conf`，三件事是为这个项目专门配的：

- `client_max_body_size 64m` 对齐 `MAX_REQUEST_BODY_SIZE`。nginx 默认 1MB，不改的话上传被它
  先拦掉，返回的 HTML 错误页不带业务信封。
- `proxy_read_timeout 86400s` + `Upgrade` 头，否则 WebSocket 和 SSE 每 60 秒断一次。
- `proxy_buffering off`，否则事件流被攒在反代里，表现为"本地正常、生产收不到"。

演示用的方法限制默认关闭。示例只允许 GET 和 POST，会拦截浏览器的 OPTIONS 预检，仍允许部分写入。

### 端口

模板将 `PUBLISH_HOST` 设为 `127.0.0.1`，Nginx 默认使用 `HTTP_PORT=8080`，MinIO 使用 9000，
控制台仅监听本机 9001。旧部署未设置 `PUBLISH_HOST` 时仍会监听所有网卡，未设置 `HTTP_PORT`
时回退到 80。MySQL 和 Redis 只走内部网络。对外提供服务前配置 HTTPS、访问控制和跨域策略，
并同步调整 WebSocket 与 SSE 的来源白名单。

### 更新

旧库先阅读[升级注意事项](../README.md#已有部署升级)，备份数据并检查历史凭据和通知积压。

```bash
docker compose up -d --build --wait api nginx    # 启用通知时同时更新 worker
```

推到镜像仓库时把 `IMAGE_TAG` 改成版本号或 git sha。一直用 `latest` 的代价出现在要回滚的时候：
那时 `latest` 指向的已经是出问题的那个。

## 目录结构

接口按版本划分，新增版本时在 `app/api/` 下新建 `v2/`，并在 `app/api/router.py` 中挂载即可，v1 保持不变。

```
app/
├── main.py                    # 应用入口，挂载 API_PREFIX
├── config.py                  # 配置（含 api_prefix，默认 /api）
├── core/                      # 技术内核：无 IO、无外部连接
│   ├── exceptions.py          # 异常 → 状态码/业务码/文案 映射表
│   ├── logger.py              # structlog + 标准 logging 的渲染链，两个入口各调一次
│   ├── requestid.py           # 请求 id 上下文 + 给日志补 request_id 的处理器
│   ├── security.py            # 密码哈希（bcrypt）
│   ├── codes.py               # 与前端约定的协议码（成功码、登出/续签流程码）
│   ├── response.py            # 统一响应信封 R[T]
│   ├── pagination.py          # 分页入参 PageQuery / 出参 Page[T]
│   ├── clientip.py            # 请求来自哪个 IP（信不信代理头由 TRUST_PROXY 定）
│   ├── useragent.py           # 从 User-Agent 认出浏览器和操作系统
│   ├── crypto/                # 接口传输加解密
│   │   ├── envelope.py        # 算法：RSA 包 AES 密钥 + AES-GCM 包 body
│   │   ├── messages.py        # 报文：换请求体/响应体，重算内容相关的头
│   │   └── route.py           # 策略：CryptoRoute + @api_encrypt
│   ├── excel/                 # Excel 导入导出（只做编解码，不认识业务）
│   │   ├── columns.py         # 列声明，挂在行模型的字段上
│   │   ├── writer.py          # 导出：分批写、落磁盘临时文件
│   │   ├── reader.py          # 导入：分批读、逐行校验、错误带行号
│   │   └── response.py        # xlsx 下载响应，发完删临时文件
│   └── operlog/               # 操作日志
├── shared/                    # 跨模块共享、且不属于任何上下文的东西
│   └── enums.py               # Status（启用/停用），对齐前端字典 sys_normal_disable
├── infra/                     # 技术实现：持有连接、要挂进 lifespan
│   ├── db/                    # 数据库设施：引擎 + 会话 + 列类型
│   │   ├── base.py            # Base / AuditedBase / TenantBase，Alembic 认这份 metadata
│   │   ├── engine.py          # 异步引擎和连接池
│   │   ├── session.py         # 会话工厂、请求级会话（不自动提交）
│   │   ├── mixins.py          # 审计字段 AuditMixin / 软删除 SoftDeleteMixin
│   │   ├── tenant.py          # 租户列 TenantScoped
│   │   ├── identity.py        # 当前操作者上下文，审计列从这里取
│   │   └── scoping.py         # 自动补租户条件、自动填审计列
│   ├── mail/                  # 邮件设施：发信客户端 + 拼信 + 身份解析
│   │   ├── client.py          # 发信流程、SMTP transport、异常翻译
│   │   ├── config.py          # SMTP 配置、按次账号、发件身份回落
│   │   ├── message.py         # 按 RFC 5322 拼 EmailMessage
│   │   └── exceptions.py      # 三类邮件异常和它们的 HTTP 映射
│   ├── sms/                   # 短信设施：发送流程 + 可换的通道
│   │   ├── config.py          # 通道配置：走哪家、用什么身份、单号日限多少
│   │   ├── message.py         # 一条待发短信 + SmsTransport 端口
│   │   ├── client.py          # 发送流程、通道选择、LogTransport、号码脱敏
│   │   ├── quota.py           # 单号当日额度，对应 sms4j 的 account-max
│   │   ├── tencent.py         # 腾讯云通道：TC3 签名 + 错误码翻译
│   │   └── exceptions.py      # 四类短信异常和它们的 HTTP 映射
│   ├── ipregion/              # IP → 归属地
│   │   ├── ip_region.py       # 非法 / 内网 / 公网三段判断、地址库端口、全局单例
│   │   ├── xdb.py             # ip2region 的 xdb 地址库
│   │   └── data/              # 自带的 v4 库文件（11MB），更新做法见里面的 README
│   ├── redis/                 # redis 设施：客户端 + 建在它上面的能力
│   │   ├── client.py          # key 自动加前缀的 redis 客户端
│   │   ├── keyspec.py         # 每个命令的 key 长在第几个参数上
│   │   ├── codec.py           # 哪些类型可以进 JSON 缓存
│   │   ├── counter.py         # 带过期时间的原子计数器
│   │   └── sequence.py        # 业务单号发号器
│   ├── realtime/              # 实时推送内核：两种传输共用的一切
│   │   ├── registry.py        # 连接注册表，一个用户允许多条连接、多种传输
│   │   ├── connection.py      # 出站缓冲、背压判定、ConnectionSink 端口
│   │   ├── broker.py          # Redis Pub/Sub 订阅与投递
│   │   ├── models.py          # 跨实例消息协议
│   │   ├── inbound.py         # 上行信封、处理端口、回执
│   │   ├── dispatcher.py      # 上行消息按 type 找处理器的路由表
│   │   ├── session.py         # 长连接复核登录状态的最小契约
│   │   └── runtime.py         # lifespan 装配及 send_to_user / send_to_all
│   ├── websocket/             # WebSocket 传输
│   │   ├── sink.py            # 消息怎么交给 socket，关闭码写进关闭帧
│   │   └── handler.py         # 消息循环、心跳、会话复核和传输异常处理
│   └── sse/                   # SSE 传输
│       ├── sink.py            # 把写协程的推转成响应体生成器的拉
│       ├── stream.py          # text/event-stream 帧格式化和响应头
│       └── handler.py         # 事件流生成器：心跳、会话复核、结束事件
└── api/
    ├── router.py              # 汇总各版本路由
    ├── realtime.py            # 两种传输共用的握手认证适配
    ├── websocket.py           # /resource/websocket 握手认证和消息处理
    ├── sse.py                 # /resource/sse 握手认证和事件流
    ├── deps.py                # 共享依赖（RedisDep / MailerDep / SessionDep / 连接注册表）
    ├── exception_handlers.py  # 按映射表构造统一信封的错误响应
    ├── middleware.py          # 全局中间件（给每个请求定 id 并带回响应头）
    └── v1/
        ├── router.py          # 汇总 v1 各模块路由
        └── endpoints/         # 不属于任何业务上下文的接口
            ├── general.py     # GET /api/v1/
            └── health.py      # GET /api/v1/health

tests/                         # 目录结构与 app/ 一一对应
├── conftest.py                # client / v1_prefix fixture
├── core/
├── infra/
└── api/v1/                    # 测试结构镜像源码，core/crypto/ 对 core/crypto/
```

### 业务模块放哪

业务代码**按限界上下文垂直切分**，一个上下文一个目录。**模块内部分几层看复杂度，分两档，
新模块默认走普通档**——分层是控制复杂度的工具，给一个只有几十行规则的模块建四层目录，
最后每个目录里躺着一个文件，阅读成本反而更高。

**普通档（默认）：业务文件平铺，接口层进 `api/`。** 适用于技术能力型模块、配置字典 CRUD、
纯查询报表。现成范例 `app/modules/captcha/`（图形验证码，见下文）：

```
app/modules/captcha/
├── README.md              # 对外入口、业务规则在哪、已知缺口
├── api/
│   ├── deps.py            # 装配：接口 ← 实现，全模块唯一一处。不随版本变
│   └── v1/
│       ├── routes.py      # 接口层：解析入参 → 调 service → 转响应（不含业务 if）
│       └── schemas.py     # 接口层：对外契约
├── service.py             # 应用层：用例编排 + 本模块全部业务规则
├── repository.py          # 基础设施层：持久化，key 规范和 TTL 都收在这里
├── generators/            # 基础设施层：模块特有的能力，一种实现一个文件
├── constants.py           # 不需要配置化的常量
└── exceptions.py          # 业务异常 + 它们的 HTTP 映射
```

平铺**不等于不分层**，只是业务那几层不落成目录，职责对应关系一点没变。`api/` 下按
"会不会因为发 v2 而出现第二份"分：会的进 `v1/`，装配不随版本变所以留在 `api/` 根上。

**装配写哪个文件，由"谁会用到它"决定，只有两个去处：**

| 谁会用到 | 写哪 | 例子 |
| --- | --- | --- |
| 别的模块也要拿 | 模块根 `dependencies.py` | `UserServiceDep`、`DictDataServiceDep`、`CurrentUserDep` |
| 只有本模块的路由用 | `api/deps.py` | `UserLabelsDep`、`MenuCallerDep`、`TenantAdminServiceDep` |

判据是**跨模块 import 对方的 `api/` 是不允许的**——`api/` 是模块的私有面，里头是路由、
schema 和展示用的 labels。这条以前只写在几个文件的 docstring 里，靠人记，结果被违反了 11 次；
现在由 `pyproject.toml` 的 `[tool.importlinter]` 契约卡住，见下文「架构契约」。

同一条规则反过来也成立：`dependencies.py` **不许 import 本模块的 `api/`**。展示用的 labels
依赖 `api/labels.py`，所以 `XxxLabelsDep` 一律待在 `api/deps.py`——写进 `dependencies.py` 的话，
每个 import 本模块装配的人都会被传递地拖进本模块的 `api/`。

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
带 ORM 模型的模块还要去 `migrations/env.py` 的 import 清单补一行。

`app/modules/tenant/` 有模型和用例那两层，对外只暴露 `service.py`，还没有自己的接口；
`app/modules/client/`（授权客户端）除了给 auth 用的授权校验，还挂着 `/system/client` 那几条
增删改查、状态修改和导出；`app/modules/emailcode/`（邮箱验证码）和
`app/modules/smscode/`（手机验证码）没有模型，发码的接口挂在 auth 那边；
`app/modules/dept/` 也是这两层（登录时拿它把部门名填进会话）。缺口列在各自的 `README.md` 里。
`app/modules/logininfor/`（登录日志）由 auth 写入，自己挂着 `/monitor/logininfor` 那几条查、
导出、删、清空的管理接口。
`app/modules/message/`（实时消息）只有两条规则 —— 客户端从 WebSocket 上行请求"发给某些人"或
"发给所有人"时准不准发，没有模型也没有 HTTP 接口；它把两条上行命令的处理器登记进 dispatcher，
消息类型在 `dependencies.py` 绑，用例本身不认识线上协议。
`app/modules/auth/` 做了注册和登录（见下文），它额外暴露一个 `CurrentUserDep`：别的模块要
"当前登录的是谁"就声明它，不要自己去解 `Authorization` 头。

**路由也放在模块内**，全局 `app/api/` 只留真正跨模块的东西（汇总路由、共享依赖、异常处理器、
中间件）和 health 这类无主接口；新增模块时在 `app/api/router.py` 加一行挂载即可。这样一次
需求的改动集中在一个目录里，将来拆服务时能整包搬走。

### 依赖注入

用 FastAPI 自带的 `Depends`，装配按上表分在 `dependencies.py` 和 `api/deps.py`，
**不引入 `dependency-injector` 这类 DI 容器**：

```python
CaptchaServiceDep = Annotated[CaptchaService, Depends(get_captcha_service)]


async def get_captcha_code(service: CaptchaServiceDep) -> R[CaptchaResponse]: ...
```

不是"不需要依赖注入"——服务本身就是构造函数注入，`Depends` 也是个带请求级缓存的容器。

不上第三方容器的关键理由是**请求级 scope**。整个事务模型建立在"一个请求一个会话、整张对象图
共用它"上（`infra/db/session.py`），靠的就是 `Depends` 默认 `use_cache=True`——`SessionDep`
在同一个请求里解析多少次都是同一个会话对象，事务边界因此落得住。`dependency-injector` 没有
请求 scope，它的 `Factory` 每次解析都新建；换过去之后一个用例里的写操作会散进好几个事务，
而这种 bug 只在并发写和部分失败时才显形。

**第二个进程入口已经出现了**（taskiq worker），但它没有把天平推向容器。同一张对象图被两条路
装配时，解法是把构造抽成一个只收会话的纯函数，两边共用：

```python
# app/modules/notification/wiring.py —— HTTP 和 worker 共用这一份
def build_delivery_service(session: AsyncSession) -> DeliveryService: ...


# api/deps.py            外面套 Depends(SessionDep)   → 请求级会话
# core/taskqueue/handlers.py  外面套自己开的会话        → 任务级会话
```

以前 `DeliveryService` 的适配器表和模板注册表在两边各写一遍，`AudienceResolver` 的仓储也是，
改一处漏一处就会出现"接口投递走邮件、后台补投不走"这种只在一条路上复现的故障。

**这个决定可以安全推迟**：`Annotated[X, Depends(...)]` 是隔离带，将来换容器时端点签名一行不动。
真到了非换不可那天，优先看 `svcs`——它有明确的请求 scope，且设计上和 `Depends` 共存而不是取代。

### 架构契约

分层规则不靠人记，写成 `pyproject.toml` 的 `[tool.importlinter]`，CI 每次跑：

```bash
uv run lint-imports
```

五条契约，每条上面都注明它挡的是哪个具体问题：

| 契约 | 挡什么 |
| --- | --- |
| 装配层分层 | `dependencies.py` 之间逆向或成环 |
| 模块之间不许 import 对方的 `api/` | 私有面被跨模块拿走 |
| permission 不许 import auth | auth ↔ permission 死环 |
| infra / shared 不许 import 业务模块 | 设施反向依赖业务 |
| core 通用件不许 import 业务模块 | 同上，taskqueue 是明示的例外 |

它查的是**间接链**，不只是直接 import。比如把 `menu/api/deps.py` 合回 `menu/dependencies.py`，
报的就是 `permission → menu → auth` 这条三跳环——这类环人工 review 基本看不出来。

改动被拦下时，先看契约上方的注释：那里写着这条边为什么不该存在，以及原来是怎么绕过去的。

技术设施分 `core/` 和 `infra/` 两层，**分界是会不会碰 IO**：无 IO 的技术内核（异常映射、
操作日志采集端）放 `core/`，碰 IO、持有连接、要挂进 lifespan 的（redis、发号器，以及以后的
数据库、MQ、对象存储）放 `infra/`。依赖方向只能是 `api → infra → core`，反过来不行。

`infra/` 里**一个设施一个子包**：`client.py` 是设施本身，建在它上面的能力各占一个模块
（`redis/counter.py`、`redis/sequence.py`），`__init__.py` 只导出设施本身。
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

## 响应字段脱敏

同一个字段，有权限的人看明文，没权限的人看掩码。打在 API schema 的字段上，序列化那一刻按
当前调用链的身份决定输出什么。

```python
from typing import Annotated

from app.core.sensitive import Sensitive, Strategy


class UserResponse(BaseModel):
    email: Annotated[str, Sensitive(Strategy.EMAIL, perms=[UserPerm.EDIT])]
    phonenumber: Annotated[str, Sensitive(Strategy.PHONE, perms=[UserPerm.EDIT])]
```

现成的策略：`PHONE` `EMAIL` `ID_CARD` `BANK_CARD` `CHINESE_NAME` `ADDRESS` `IPV4`，不够用就在
`app/core/sensitive.py` 的 `_STRATEGIES` 里补一条。

判定规则，按顺序：

- **拿不到判定函数一律脱敏。** 匿名接口、定时任务、脚本都是这种。默认放行的话，漏设上下文
  的表现是明文照常返回，没有任何地方报错。
- **`perms` 里持有任意一条就看明文**，通配规则和接口鉴权同一套（`permission/matcher.py`）。
- **`perms` 留空表示只有管理员能看**，不是不限。`satisfies` 对空要求返回放行，那条语义用在
  接口鉴权上是对的（没声明就是不限），字段脱敏下正好反过来。
- **超管、以及开了多租户时的租户管理员看全部明文**，按身份特判。这一条和 `require_perm` 的
  "超管不特判、靠通配符自然覆盖"相反：空 `perms` 根本走不到匹配那一步，不特判的话那些字段
  连超管都看不见。

两个必须知道的边界：

- **回自己数据的接口要挂 `allow_self_view()`**，否则用户在个人中心看不见自己的手机号。
  它放行整个响应，挂之前确认这个接口一条别人的数据都不会回。RuoYi 为同一个问题单开了一份
  不带注解的 `ProfileUserVo`，代价是同一个对象有两份契约。
- **Excel 导出单独走了一遍。** 导出取值用 `getattr` 不经过序列化，注解自动生效的那条路在
  导出上是断的，由 `core/excel/writer.py` 显式调一次补上。新写别的绕过 Pydantic 序列化的
  输出通道时要一起想到这件事。

只能标在 `str` / `str | None` 上，标错类型 import 期就抛。它只挂序列化，入站校验一行不改——
否则掩码会被当成真值写回库里。

和 `core/redact.py` 分工：那边按 key 名判断，管日志和操作日志落库的请求体，与调用者无关；
这边按字段声明判断，管给调用者看的响应体。

## 响应字段翻译

库里存的是 id，前端要的是那个 id 对应的东西。用户头像就是这种：`sys_user.avatar` 存文件
记录的 id，前端要的是能塞进 `<img src>` 的地址。对应 RuoYi 的 `@Translation`。

```python
from typing import Annotated

from app.core.translation import TransType, Translated


class UserResponse(BaseModel):
    avatar: Annotated[int | None, Translated(TransType.OSS_ID_TO_URL)] = None
```

```python
# 路由或它调用的加载器里，返回响应之前把这一页的对照表备好
provide_translations(TransType.OSS_ID_TO_URL, await oss.urls_of(avatar_ids))
```

**取数不在这一层。** 序列化发生在 endpoint 返回之后，而 pydantic 的序列化函数不能 await，
走到翻译这一步已经没机会查库了。所以对照表必须由调用方提前备好，这一层只负责换。好处是
一页几十行一次查完，逐行翻译会是几十次往返。

三条规则：

- **没备表就抛。** 漏备的表现会是所有人的头像凭空消失，而没有一处报错，前端只当这批人都
  没设过头像。抛出来的是 pydantic 包了一层的 `PydanticSerializationError`，原始那句
  `UntranslatedFieldError: 这次调用没备 … 的对照表` 在它的消息里。
- **备了表、但表里没有那条 id，给 null。** 文件删了、引用它的那行还在，那一行就是"没有"。
  这两种情况分开，才能把"路由漏了备"和"东西被删了"区分开。
- **同一种翻译备两次是合并不是替换。** 一次响应里可能有两批 id 分头取，后备的顶掉先备的
  话，先那批字段会变成翻不出来。

谁负责备表：

- **user 模块**在 `api/binding.py` 的 `UserBindingLoader` 里备。每条回用户的接口都要先过
  这个加载器，备在那里就没有"漏调"这回事；搬到路由上就是八处要记得。
- **role 模块**的授权穿梭框那两条自己备（`api/v1/routes.py` 的 `provide_avatar_urls`），
  它们走的是 `UserService.list_users`，不经过上面那个加载器。

新加一种翻译：在 `TransType` 里加一个成员，字段上标一次，然后在能拿到全部 id 的那一层
备表。翻译结果的类型固定是 `str | None`，声明只能标在 `int` / `int | None` 上。

它只挂序列化，入站校验一行不改——收进来的仍然是那个 id，翻译结果不会被写回库里。和
`core/sensitive.py` 的分工：两边都在序列化那一刻改写输出，那边按调用者的身份决定给不给，
这边按对照表决定给什么。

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
- **落库到 `sys_oper_log`**，由 `app/modules/operlog/sink.py` 的 `DbSink` 实现 core 定义的
  `LogSink` 端口，`main.py` 的 lifespan 里装上。采集层不知道有数据库这回事，换成 Kafka 或
  文件只需要再写一个 `write()`。
- **操作人类别由接口声明**：`operator_type=OperatorType.MOBILE`，默认 `MANAGE`。和 RuoYi 一样
  不去猜——同一个接口被 App 和后台都调时，猜出来的值会把这一列变成噪声。
- **IP 归属地**由 `app/infra/ipregion/` 算：非法 IP → `XX XX`，内网 → `内网IP`，公网查地址库。
  用的是 ip2region 的 xdb，**库文件跟着仓库走**（和 RuoYi 一样），拉下来就有城市名，不用配。
  更新库是把 `IP_REGION_V4_XDB_PATH` 指到新文件，不用发版；换别家的库是再实现一个
  `RegionLookup`。IPv6 的库 35MB，没进仓库，不配的话 IPv6 地址是"未知"。
- **"操作人"、"部门"和"租户"只有需要登录的接口才有。** 它们来自 `request.state.user`，由认证模块的
  `CurrentUserDep` 在解析令牌时挂上去；匿名接口（登录、发码）记不出人，租户落到 `000000`。
- **认证接口（登录、登出、注册）不标 `@oper_log`**，它们进的是登录日志 `sys_logininfor`：
  那张表有客户端、浏览器、操作系统、失败原因，而登录时还没有身份可填进"操作人"。
  RuoYi 也是这么分的，它的 `AuthController` 上一个 `@Log` 都没有。

`TRUST_PROXY` 控制是否从 `X-Forwarded-For` 取 IP。该头客户端可伪造，只有确认前面挂了会覆写
它的可信代理时才开——审计日志里一个能被伪造的 IP 比没有 IP 更糟。接口限流按 IP 分桶时读的
是同一个判断，所以这一个开关关系到两件事。

## 数据库

MySQL 8，SQLAlchemy 2.0 异步，驱动是 `asyncmy`。建库时字符集必须和连接串一致：

```sql
CREATE DATABASE skroc DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
```

MySQL 的 `utf8` 只有 3 字节，存 emoji 会报错；库建成 `latin1` 的话，密文 base64 侥幸能存，
中文明文列会静默变问号。

```python
from app.api.deps import SessionDep  # 接口里用依赖
from app.infra.db import get_session_factory  # 定时任务 / CLI 里用工厂
```

**会话不会自动提交。** 事务边界属于用例（`application/commands.py`），写完要自己
`await session.commit()`。依赖里按"请求成功就提交"会让一个用例里的多次写各成一个事务，中间
失败就留下写了一半的数据。代价是忘了提交时数据被静默丢掉——所以写用例的测试要断言数据真的
落库了，只断言返回值发现不了。

ORM 模型不放 `infra/db/`，跟着各自的业务模块走（`<模块>/infrastructure/models.py`，平铺档
是 `<模块>/models.py`），都继承 `app.infra.db.Base`。范例见 `app/modules/user/models.py`。

### 通用列：审计、软删除、租户

三个基类按"带哪些公共列"分，对应 RuoYi 的 `BaseEntity` / `TenantEntity`：

| 基类 | 公共列 | 什么表用 |
| --- | --- | --- |
| `Base` | 无 | 关联表、日志表（`sys_user_role` 这类只有两个外键的） |
| `AuditedBase` | 审计字段 | 全局表（菜单、租户表自己） |
| `TenantBase` | 审计字段 + `tenant_id` | 绝大多数业务表 |

```python
class User(SoftDeleteMixin, TenantBase):
    __tablename__ = "sys_user"
```

- 审计字段 —— `create_dept` / `create_by` / `update_by` / `created_at` / `updated_at`。前三个
  由 `scoping.py` 的 `before_flush` 自动填，两个时间戳走数据库的 `CURRENT_TIMESTAMP`。
- `tenant_id` —— `varchar(20)` 默认 `'000000'`（跟 RuoYi 一致，存量数据导过来不用转换）。
  当前租户放 `ContextVar`（`app/core/tenant.py`），请求入口设，`tenant_scope()` 给后台任务用。
- `SoftDeleteMixin` —— `del_flag`，`"0"` 存在、`"1"` 删除（对齐 RuoYi 的
  `logicNotDeleteValue` / `logicDeleteValue`）。

**软删除没有并进基类，它和"租户 + 审计"不是同一批表。** RuoYi 有 10 张表继承 `TenantEntity`，
其中只有 4 张带 `@TableLogic`——字典、公告、岗位、OSS 这些有租户和审计但不软删除。并进去等于
给它们凭空加一列没人维护、永远等于 `'0'` 的 `del_flag`。要软删除就自己加上 `SoftDeleteMixin`。

**`tenant_id` 和 `del_flag` 上都不建单列索引，索引由各张表在 `__table_args__` 里声明成复合的。**
`del_flag` 只有两个值且 99% 的行都一样，单列索引优化器基本不走，只剩写放大；`tenant_id` 的单列
索引则会和 `(tenant_id, …)` 那些复合索引重复——最左前缀本来就覆盖了单列查询。代价是可能忘记
建，所以 `tests/infra/db/test_tenant.py` 会遍历 metadata，卡住任何 `tenant_id` 不是某个索引最左列
的表。`sys_user` 上是 `(tenant_id, username)` 唯一索引 + `(tenant_id, del_flag)`。

**租户条件自动补，软删除条件要自己写。** 两者的取舍不一样：

```python
# 开了 TENANT_ENABLED 且当前调用链上有租户时，tenant_id 条件由监听器补上
select(User).where(User.del_flag == DelFlag.EXISTS)
```

租户走自动（`app/infra/db/scoping.py`，对应 RuoYi 的 `TenantLineInnerInterceptor`）：漏写一个
条件就是跨租户数据泄露，模块多起来之后靠 review 一定漏。`with_loader_criteria` 覆盖 select、
只选列、`count`、`exists`、join、关系加载，以及 ORM 的 `update` / `delete`，`session.get()` 拿
别的租户的主键返回 `None`；不覆盖 `text()` 原生 SQL 和 Core 的 `insert()`。跨租户查询显式豁免：
`stmt.execution_options(skip_tenant_filter=True)`。

**没有租户上下文时一个条件都不补**（和 RuoYi 在租户 id 为空时忽略整张表一致）。所以登录、注册
这些拿到身份之前的查询仍然要把租户当参数传进 repository，而漏挂认证依赖的端点会看得见所有
租户——挡住它的是接口上的 `CurrentUserDep`。

软删除保持手写：自动过滤只能作用于 select（作用于 update 会让"把 del_flag 置成 1"这次软删除
自己把自己过滤掉），这种一半自动比全手写更容易误判；而且导出、回收站这类要看已删除数据的
场景需要留口子。条件收敛在各模块的 `repository.py`，那里查询语句是有限的几条。

**软删除和唯一索引会互相绊。** `sys_user` 的唯一约束是 `(tenant_id, username)`，软删除后行还在
表里，名字就被永久占着——重新注册同名会撞 1062，而冲突的那一行业务查询根本看不见。MySQL 没有
部分唯一索引（PostgreSQL 的 `WHERE del_flag='0'` 用不了），所以删除时要把名字腾出来，
见 `User.mark_deleted()`。**给带软删除的表加唯一约束时都要先想这一条。**

`DATABASE_POOL_RECYCLE` 必须小于 MySQL 服务端的 `wait_timeout`（默认 28800 秒）。服务端
单方面掐掉空闲连接后，池里的死连接会以 `Lost connection` 随机打到某个请求上，而且只在低峰期
复现。`pool_pre_ping` 已经默认开着，兜住漏网的那些。

### 迁移

```bash
uv run alembic upgrade head  # 应用已有迁移
uv run alembic check         # 检查模型和数据库之间是否还有差异
```

连接串由 `migrations/env.py` 从 `.env` 读，`alembic.ini` 里的 `sqlalchemy.url` 故意留空——
那个文件要进 git。

**加了新模块的 ORM 模型，必须去 `migrations/env.py` 的 import 清单里补一行。** 漏掉的话
autogenerate 在 metadata 里看不见那张表，会把它当成"库里多出来的表"生成 `drop_table`，
review 时看起来完全正常。

列的 `server_default` 给空串时要写成 `text("''")`，不能直接给 Python 的 `""`。后者
autogenerate 每次都会拿它和数据库报回来的 `''` 比，判定不一致，生成一条只改默认值的空迁移。
改完先执行 `upgrade head`，再用 `alembic check` 检查差异。确实需要更改表结构时，
用 `uv run alembic revision --autogenerate -m "描述本次变更"` 生成新版本并复核。

### 初始数据

`alembic upgrade head` 会建立默认租户、部门、角色、菜单、客户端、字典和系统参数。
首次部署后，预置管理员处于待激活状态，运行 `uv run python -m scripts.init_admin` 设置独立密码。
两个历史数据权限测试账号默认停用。脚本只接受待初始化标记，不会改写已激活或手工停用的账号。
自动化部署可以使用 `--password-stdin` 从受保护的管道读取一行密码。不要将密码写入命令参数。

只对结构与版本均已确认的数据库使用 Alembic 的 stamp 命令。跳过数据迁移会遗漏权限与账号初始化。

### 演示数据

**仅限隔离的开发库。** 此脚本写入使用共享演示密码的账号，请勿在真实部署中执行。

```bash
uv run python scripts/seed_demo.py            # 5 家租户，每家 12 部门 / 12 岗位 / 6 角色 / 40 用户
uv run python scripts/seed_demo.py --reset    # 清掉上一轮再造
uv run python scripts/seed_demo.py --reset-only
```

生成账号的密码统一是 `123456`，每家租户的管理员都叫 `admin`。六种数据范围各建一个角色并绑好
用户，登进去逐个切换就能看出过滤条件生效没有。

**这件事不写进迁移。** 迁移每个环境都会跑、而且只跑一遍，演示数据放进去等于往生产插假账号，
还没法换个量级重来。脚本给生成的行都打了标记（`remark = 'seed-demo'`、默认租户里的用 `demo_`
前缀），`--reset` 只删带标记的，初始数据和你自己建的账号一行不动。

账号分两套，别记混：

| 在哪 | 账号 | 密码 |
| --- | --- | --- |
| 新建的那几家租户（租户号是随机生成的，不是 `000000`） | `admin`、`u001`~`u040` | `123456` |
| 默认租户 `000000` | `demo_u001`~`demo_u020` | `123456` |

默认租户里的带 `demo_` 前缀，是因为那家租户不能整个删，`--reset` 只能靠前缀认出哪些是脚本
造的。每 12 个账号停用一个（`u012`、`u024`…），用来测状态筛选和停用拦截，撞上会提示"账号
已停用"，不是密码错。

### 把演示数据放到部署环境

脚本读 `DATABASE_URL`，指哪打哪，所以部署环境上就是同一条命令。三个前置条件：

```bash
uv run alembic upgrade head          # 1. 库先到最新，脚本要读 sys_menu 配套餐
                                     # 2. Redis 要在，字典和参数的缓存要写
uv run python scripts/seed_demo.py   # 3. 跑
```

**接真实用户之前必须先清掉。** 这批账号密码全是 `123456`，其中 5 个还是租户管理员，留着就是
现成的入口：

```bash
uv run python scripts/seed_demo.py --reset-only
```

清完只剩初始数据和你自己建的账号。**清理这一步不会自动发生**，没有任何东西会提醒你，上线前
自己确认一次 `SELECT COUNT(*) FROM sys_tenant WHERE remark = 'seed-demo'` 是 0。

### 写数据迁移

**数据迁移里不要 import ORM 模型。** 模型跟着代码演进，而迁移是历史快照：今天 `Dept` 有
`ancestors`，半年后这列改了名，那条老迁移就会在新环境上炸，而它本该原样重现当时的状态。用
`sa.table()` / `sa.column()` 声明当时那一刻的列：

```python
sys_dept = sa.table("sys_dept", sa.column("dept_id", sa.BigInteger), ...)


def upgrade() -> None:
    op.bulk_insert(sys_dept, [{...}])


def downgrade() -> None:
    # 按 id 精确删，整表 delete 会把系统用起来之后建的数据一起清掉
    op.execute(sys_dept.delete().where(sys_dept.c.dept_id.in_([...])))
```

没声明的列走数据库默认值。**`downgrade()` 必须写**，否则降级再升级会撞主键。

`migrations/versions/` 里 autogenerate 出来的部分是生成物，不手改，ruff 已排除。数据迁移
alembic 生成不了，只能手写，但同样别去改已经跑过的那些。但**生成出来的脚本要读一遍再执行**：
`--autogenerate` 认不出改名，把列改个名字会生成"删旧列 + 加新列"，跑完数据就没了。

## 密码哈希

```python
from app.core.security import dummy_verify, hash_password, verify_password
```

用 bcrypt 而不是 argon2id，理由只有一条：RuoYi 用 hutool 的 `BCrypt`，库里存的是 `$2a$10$…`，
pyca/bcrypt 认这个前缀，**存量用户导过来不用重置密码**。换 argon2 就得让所有人先改一次密码。

三个必须知道的行为：

- **密码有 72 字节上限。** bcrypt 只看前 72 字节，pyca/bcrypt 5.0 起超长直接抛 `ValueError`
  而不是静默截断。中文一个字 3 字节，25 个汉字就超了——所以 `hash_password` 会抛
  `PasswordTooLong`（已登记成 400），接口层的 schema 还要按**字节数**限长，给出字段级报错。
- **`verify_password` 永远不抛异常。** 哈希串为空或格式不对都返回 `False`。`password` 列默认是
  空串，从没设过密码的账号来登录，正确结果是"密码错误"而不是 500。
- **账号不存在时要调 `dummy_verify()`。** 不调的话"查无此人"是一毫秒、"密码错了"是几百毫秒，
  掐表就能把注册过的账号一个个筛出来。

`PASSWORD_BCRYPT_ROUNDS` 默认 12，每加 1 耗时翻倍。轮数记在哈希串里，调大不影响存量密码，
只有重新设置密码时才用新轮数。

## Redis

所有 key 由 `PrefixedRedis` 在 `execute_command` 一层统一加前缀（`REDIS_PREFIX`，默认 `skroc`），
业务代码不用手拼前缀，`pipeline`、Lua 脚本、`lock()`、`scan` 都覆盖到了。

pub/sub 的频道名同样加前缀。频道和 keyspace 是两套命名空间，但共用一个 redis 的两套部署必须
互相收不到对方的消息，否则另一套的实时推送会进本部署的 websocket 连接。收到的消息里频道名会
还原成不带前缀的，订阅方看到的始终是自己订的那个名字。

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

### 原子计数器

限额、失败锁定这类"数着数着要自己过期"的计数用 `redis/counter.py`：

```python
from app.infra.redis.counter import incr_with_ttl

await incr_with_ttl("quota:user:1", ttl=timedelta(minutes=1))  # 只在创建时设过期
await incr_with_ttl("lockout:alice", ttl=timedelta(minutes=10), renew=True)  # 每次都往后推
```

自增和设置过期在同一条 Lua 里完成。分两条命令发的话，进程在中间挂掉就留下一个永不过期的
计数器，那个 key 上的限额和锁定再也不会自己解除，只能人工进 redis 删。

`renew` 选哪个看计数器在计什么：按周期归零的（发号、每日限额）用默认，"最后一次动作之后
安静满 N 分钟才解除"的（登录失败锁定）用 `renew=True`——不续期的话，攻击者卡着窗口边缘就能
一直试下去。业务单号发号器 `redis/sequence.py` 建在这个原语上。

### 限流

固定窗口，建在上面那个计数器上。接口层挂依赖，不用中间件：

```python
from app.api.ratelimit import rate_limit

@router.post(
    "/login",
    dependencies=[Depends(rate_limit("login_ip", limit=10, window=timedelta(minutes=5)))],
)
async def login(...): ...
```

超了抛 `RateLimited`，异常处理器转成 429 + `Retry-After`，接口里不用写任何判断。

已经挂上的四条：`GET /auth/code` 1 分钟 10 次，`POST /auth/email/code` 和
`POST /auth/sms/code` 各 1 分钟 5 次，`POST /auth/login` 5 分钟 10 次。别的接口按需要自己挂，
阈值跟着部署环境定。

限的维度是 IP，取自 `client_ip()`，信不信 `X-Forwarded-For` 由 `TRUST_PROXY` 一处决定——
没挂可信代理却开着它，攻击者每次换一个伪造值就是一个"新 IP"，限流等于没开。
身份维度（同一个账号被换着 IP 撞）不在这里做，那是登录失败锁定 `LoginLockout` 的事，
它拿到的是解析好的凭据，key 里还带着租户。

阈值写在路由声明处不做成配置项：每个场景两个配置项会让 `.env` 涨到没人看，而这些数字改一次
就得重启，还不如跟着接口一起过 code review。配置里只有一个总开关 `RATE_LIMIT_ENABLED`
（压测和本地开发可以关）。

窗口是固定的不是滑动的，边界上最多能放过两倍的量。防爆破、防刷发码不在乎这个，按量计费的
下游要精确整流的话别用它。**全站统一限流交给网关**（Nginx / APISIX）：在应用里做既拿不到业务
语义，也挡不住本该在打进来之前就被挡掉的流量。

不经过 HTTP 的调用方（定时任务、消息消费者）直接用底层的
`app.infra.redis.ratelimit.check_rate_limit`，它只回答放不放行，不抛异常。

### 分布式锁

用 redis-py 自带的，不另外封一层：

```python
async with redis.lock("order:1", timeout=30):
    ...
```

加锁走 `SET NX PX`、解锁走校验 token 的 Lua，都经过 `execute_command`，前缀自动生效。它没有
Redisson 那种自动续期，`timeout` 要选得比临界区长，否则锁会中途过期而代码毫无察觉。

## WebSocket

默认关闭。设置 `WEBSOCKET_ENABLED=true` 后注册 `/resource/websocket`，功能对齐 RuoYi：

- 握手校验登录 token 和 `clientid`，两者都是先看请求头再看查询参数（浏览器设不了请求头）；
- 按用户定向发送、全部连接群发（群发可按租户收口），一个用户允许多个设备或标签页同时连接；
- 收到 `ping` 返回 `pong`，上行的 JSON 业务消息交给 `message` 模块授权后再投递（见下）；
- 二进制消息对齐 Spring 默认空实现直接忽略，接收和发送异常统一记录；
- 单次发送默认 10 秒超时，每连接使用有界出站队列和 64KB 累计缓冲；
- Redis Pub/Sub 跨 worker、跨实例转发；channel 自动加 `REDIS_PREFIX`，避免项目间串消息；
- 长连接期间定期复核 Redis 登录会话，过期、登出或续签换 token 后关闭旧连接；
- 在 lifespan 中启动订阅，应用关闭时先停止订阅并关闭连接，再关闭 Redis。

浏览器连接示例：

```text
ws://127.0.0.1:8000/resource/websocket?Authorization=<token>&clientid=<client-id>
```

握手被拒绝时，服务端**先完成握手再发关闭帧**，前端可以在 `onclose` 里按关闭码和 `reason`
分流；如果在 `accept` 之前关闭，服务器会把握手降级成 HTTP 403，浏览器只能拿到 `1006`，
认证失败和网络断线区分不出来。

### 连接就绪：不要用 onopen 判断连上没有

上面这个设计有个直接后果：**认证失败时 `onopen` 照样会触发**，之后才是 `onclose(1008)`。
所以连接成功由服务端主动发的第一条消息确认，业务码 `0001`：

```json
{
  "type": "system.connection.ready",
  "request_id": null,
  "code": "0001",
  "msg": "连接成功",
  "msg_id": "3f9c1d7a…",
  "data": { "connection_id": "8d30f14b…", "user_id": 42, "transport": "websocket" }
}
```

它在连接注册进注册表**之后**才发，所以前端收到它就意味着"现在推得到了"。前端应该把
「置为已连接」「重置重连退避」「开始发心跳」全部挂在这条消息上，而不是 `onopen`：

```js
socket.addEventListener('open', () => {
  // 这里什么都还不能确定，认证失败也会走到
});
socket.addEventListener('message', (e) => {
  const { code, data } = JSON.parse(e.data);
  if (code === '0001') {
    this.reconnectAttempt = 0;   // ← 挂在这里，不是 open
    this.startHeartbeat(socket);
    this.options.onOpen?.(data);
  }
});
```

挂在 `onopen` 上的话，一次认证失败就会把重连退避清零，前端贴着服务端反复重连；心跳定时器
也会往一条马上要关的 socket 上写。

`connection_id` 是给排查用的：用户报"收不到消息"时让他把这个 id 报过来，日志里能直接捞出
这条连接从建立到断开的全部记录。

**`4001` 和 `1008` 的分工是这套码的核心**：`4001` 表示"手里这张令牌不能用了，但这次登录还
活着"，前端拿新令牌重连即可；`1008` 表示"这次登录已经结束"，前端必须停止重连。混用一个码
的话，前端要么在该重连时不连，要么在该跳登录页时死循环重连。（RFC 6455 把 4000-4999 留给
应用自定义，1008 是通用的 policy violation。）

| 关闭码 | `reason` | 出现时机 | 前端应对 |
|---|---|---|---|
| `4001` | `登录已过期` | 令牌到期，精确掐点 | 续签后重连 |
| `4001` | `令牌已轮换` | 定期复核 | 用新令牌重连 |
| `1008` | `Origin 不在允许列表` | 握手 | 配置问题，停止重连 |
| `1008` | `WebSocket 认证失败` | 握手 | 令牌无效，跳登录页 |
| `1008` | `clientId 与登录会话不匹配` | 握手 | 用当前会话的 clientid 重连一次 |
| `1008` | `登录状态已失效` | 定期复核 | 已登出或被封，跳登录页 |
| `1009` | `消息超过大小限制` | 收消息 | 客户端 bug，停止重连 |
| `1011` | `WebSocket 服务异常` | 握手 / 连接期间 | 服务端故障，退避后重连 |
| `1013` | `客户端接收速度过慢` | 推送 | 出站队列积压，退避后重连 |

「令牌已轮换」靠续签时留下的墓碑识别：`refresh()` 作废旧访问令牌的同时写一条短期标记
（`auth:rotated:<摘要>`），否则"被换掉"和"被登出"在 redis 里都只是"查不到"。墓碑只活到这张
令牌本来的寿命为止。

业务代码不直接拿连接对象，也不区分传输方式：

```python
from app.infra.realtime import send_to_all, send_to_user, send_to_users

await send_to_user(1, {...}, message_type="task.export.completed")
await send_to_users([1, 2], {...}, message_type="task.export.completed")
# 不带 tenant_id 是所有租户
await send_to_all({...}, message_type="system.maintenance.scheduled")
await send_to_all({...}, message_type="notice.announcement.published", tenant_id=tenant_id)
```

`message_type` 是必填关键字参数：加一种推送时必须先想清楚它叫什么，而不是等前端问起来才补。

用例里最好不要写死类型，把 `message_type` 绑在装配处（`app/modules/message/dependencies.py`
的 `_publish_direct` 是范例），换传输或者改类型名就不用动业务规则。

**群发不带 `tenant_id` 就是所有租户都收得到**，多租户部署里发业务内容必须带上，否则 A 租户的
内容会推到 B 租户的人面前。不带只适用于停机维护这类本来就要通知所有人的运维公告。租户是连接
登记时记下的，跨实例转发的消息里也带着它。

### msg_id：前端按它去重

每条推送信封都带一个 `msg_id`（`app/infra/realtime/models.py` 的 `RealtimeEnvelope`）。

**同一条业务消息在所有连接、所有传输、所有实例上是同一个 id。** `send_to_users` 只调
`encode_message` 一次，编出来的字符串被原样发给每条连接、也原样塞进跨实例转发的消息里。

前端为不同用途同时挂 WebSocket 和 SSE 是正常的（通知中心走 SSE、协同功能走 WebSocket），
这时一次 `send_to_user` 会同时落到两条连接上——注册表按人找连接，不按传输。前端拿 `msg_id`
认出重复的那条丢掉即可：

```js
const seen = new Set();          // 实际要用有界的（LRU 或按时间窗清理），否则只增不减
function onMessage({ msg_id, code, data }) {
  if (seen.has(msg_id)) return;
  seen.add(msg_id);
  // …处理
}
```

服务端不做传输过滤，理由是传输由客户端选：WebSocket 被网关挡掉时前端会回落到 SSE，服务端
按传输投递的话，回落之后那个用户会静默收不到消息，而这种故障只在特定网关后面复现。

`msg_id` 只在推送信封里，**没有加进 `R`**——那是所有 HTTP 接口的响应模型，往里加字段等于
每条 HTTP 响应和每份 OpenAPI schema 都多一个只有推送用得上的东西。

### 消息协议：type / data / request_id

WebSocket 和 SSE 共用一套信封。三类消息，形状只差一个字段：

```jsonc
// 上行 Command（客户端 → 服务端，只有 WebSocket 有）
{ "id": "c_001", "type": "chat.message.send", "data": { "content": "你好" } }

// 下行 Result（对某一次上行的回执）
{ "msg_id": "…", "type": "chat.message.send.result", "request_id": "c_001",
  "code": "0000", "msg": "ok", "data": { "message_id": "90001" } }

// 下行 Event（服务端主动推的，没有 request_id）
{ "msg_id": "…", "type": "chat.message.created", "request_id": null,
  "code": "0000", "msg": "ok", "data": { … } }
```

`code` / `msg` / `data` 就是 HTTP 那套信封，同一个错误换个传输不换说法。

**`type` 命名统一是 `模块.资源.动作` 三级。** 光有 `code/msg/data` 是不够的：前端收到一条
推送，分不出这是新订单还是聊天消息，只能翻 `data` 里的字段猜，而那意味着每加一种推送，前端
那段猜的代码就要改一次。两级命名在模块多起来之后一定撞名（谁都有 `create`），撞名的表现是
前端把两个模块的消息当成同一种处理。

**回执的 type 是命令的 type 加 `.result`**，由传输层统一拼，处理器不用各自声明。

**`request_id` 是客户端给的 `id` 原样带回。** 没有它，客户端并发发两条命令时对不上哪条回执
是哪条命令的：服务端并不保证按发送顺序回。

前端因此可以只写一个分发表：

```js
function onMessage({ msg_id, type, request_id, code, msg, data }) {
  if (seen.has(msg_id)) return;            // 同时挂两种传输时去重
  seen.add(msg_id);
  if (request_id) return pending.settle(request_id, { code, msg, data });
  handlers[type]?.(data);
}
```

协议自己的三个类型在 `app/infra/realtime/constants.py`：`system.connection.ready`、
`system.connection.closed`（SSE 的关闭事件）、`system.message.error`（上行被拒）。业务类型由
各模块自己定（`app/modules/message/constants.py` 是范例），**没有全局类型表** —— 那会变成谁都
不敢删的文件，也把各模块的发版绑死。

心跳走纯文本 `ping` / `pong`，不套信封。SSE 那边心跳是一行注释 `: ping`，客户端业务层看不到。

SSE 的 `event:` 字段有意**不用**业务类型，业务消息一律 `event: message`，类型在 data 那个
信封的 `type` 里。用 `event:` 的话，SSE 连接得把已经编码好的信封解回来读一次 type，而「一条
消息只编码一次」正是 `msg_id` 在所有连接上一致、前端能去重的前提。

### 上行消息：按 type 分发到处理器

WebSocket 是双向的，但**上行不是必需能力**。客户端要调用业务走普通 HTTP 更划算，那条路上有
认证、操作日志、参数校验和统一的异常信封，上行链路一样都没有。

真要用的话，传输层解出信封之后按 `type` 找处理器（`InboundDispatcher`），加一种上行能力
传输层一行不用改：

```python
async def handle_read(message: InboundMessage) -> None:
    ...
    await message.reply({"ok": True})  # → chat.message.read.result


dispatcher.register("chat.message.read", handle_read)  # 启动时调一次
```

同一个 type 登记两次直接抛 `DuplicateHandler`。不这么做的话，哪个处理器生效取决于 import
顺序，改个 import 就换了一套行为，而且不报错。

处理器是 WebSocket 世界里的 controller：解 data、开数据层上下文、调用例、把结果和异常转成
回执。**业务规则不在处理器里**，在用例里 —— 这样同一个用例 HTTP 也能调。

骨架自带的两条上行命令在 `app/modules/message`：

```json
定向：{ "id": "c_1", "type": "message.direct.send",    "data": { "recipients": [42], "body": {…} } }
群发：{ "id": "c_2", "type": "message.broadcast.send", "data": { "body": {…} } }
```

收件人由客户端指定，所以**先过授权再发布**，规则在 `MessageService`：定向只放行"发给自己"，
群发只放行超管。接自己的业务时替换那两个方法。

不校验的后果不是抽象的：收件人任意填就意味着任何登录用户都能给任意 `user_id` 推任意内容，
而那条消息在前端通知中心里和真的系统通知长得一模一样。群发的租户范围固定取发送者自己的，
不接受客户端指定 —— 那等于让人自己挑要广播给哪个租户。

上行的几种回应，都是发回**这一条**连接：

| 情况 | 回给客户端 |
|---|---|
| 不是带 `type` 的 JSON 对象 | `400` `WebSocket 消息必须是带 type 的 JSON 对象` |
| `type` 没人认领 | `400` `不支持的消息类型`，**连接不断开** |
| data 形状不对 | `400`，type 是 `system.message.error` |
| 收件人里有别人 | `403` `没有权限发送给指定用户` |
| 非超管尝试群发 | `403` `没有权限群发消息` |
| 用例本身抛异常 | `500` `消息处理失败`，**连接不断开** |

不断开是刻意的：断开会让前端当成网络故障并进入重连退避，而真正的原因只在服务端日志里；
而且前端通常同时挂着通知和别的能力，为一条发错的消息把整条连接踢掉是过度反应。

**上行只在收到它的那个实例上处理。** 别的实例看不到这条消息，也不需要看到：让别人收到东西是
投递的事，走 `send_to_users`，那条路自己会跨实例转发（`REALTIME_REDIS_CHANNEL`）。

三个已知约束：

- 上行处理跑在接收循环里，`await` 期间这条连接不收新消息、也不做登录会话复核。规则里出现
  慢查询时要改成投队列。
- 长连接不是请求，`get_current_session` 那条路上的租户 / 审计上下文填充不会执行。处理器
  自己用 `tenant_scope()` + `operator_scope()` 开（`message/handlers.py` 已经这么做），漏了
  的话业务查询一个租户条件都不补。
- **不要用 `Depends` 往 WebSocket 端点上注数据库会话**：WS 的依赖在连接建立时解析一次，会话
  会跟着连接活几个小时，几十条长连接就能耗光连接池。要查库就在用到的时候开短会话，范例是
  `message/dependencies.py` 的 `_SuperAdminGate`。

| 配置项 | 默认 | 说明 |
|---|---:|---|
| `WEBSOCKET_ENABLED` | `false` | 是否注册路由并启动 WebSocket 设施 |
| `WEBSOCKET_PATH` | `/resource/websocket` | 握手路径 |
| `WEBSOCKET_ALLOWED_ORIGINS` | `*` | 逗号分隔的 Origin；生产环境必须收窄 |
| `WEBSOCKET_TOKEN_PARAM` | `Authorization` | 握手携带 token 的名字，请求头和查询参数共用 |
| `WEBSOCKET_CLIENT_ID_PARAM` | `clientid` | 客户端标识的名字，请求头和查询参数共用 |
| `WEBSOCKET_CLIENT_ID_REQUIRED` | `true` | 是否要求 clientid 与登录会话一致 |
| `WEBSOCKET_MAX_MESSAGE_SIZE` | `64000` | 单条文本消息最大字节数 |
| `WEBSOCKET_SEND_TIMEOUT_SECONDS` | `10` | 单次向客户端发送消息的超时秒数 |
| `WEBSOCKET_OUTBOUND_QUEUE_SIZE` | `100` | 每连接最多等待发送的消息条数 |
| `WEBSOCKET_OUTBOUND_BUFFER_SIZE` | `64000` | 每连接等待发送消息的累计字节上限 |
| `WEBSOCKET_AUTH_CHECK_INTERVAL_SECONDS` | `60` | 长连接复核登录会话的间隔秒数 |
| `REALTIME_REDIS_ENABLED` | `true` | 是否启用 Redis 跨实例转发（与 SSE 共用） |
| `REALTIME_REDIS_CHANNEL` | `global:websocket` | 投递指令的 channel，运行时自动添加项目前缀 |

Redis Pub/Sub 只保证在线实时投递，不保存离线消息，也不保证重放。必须送达的通知应先落库，
WebSocket 只负责提醒前端刷新。URL 查询参数可能进入代理访问日志，生产环境后续可在保持
连接注册表和 broker 不变的情况下，将握手 token 换成短期、一次性的 ticket。

## SSE

默认关闭。设置 `SSE_ENABLED=true` 后注册 `/resource/sse`，是 WebSocket 之外的第二种推送
传输，两个可以同时开着。

**它和 WebSocket 共用同一张连接注册表和同一条 Redis 通道**，业务侧仍然只调
`send_to_user` / `send_to_all`：目标用户挂的是哪种传输由前端自己决定，业务代码一行都不用
关心。同一个用户一边连 WebSocket 一边连 SSE 也没问题，两边都会收到，**前端按信封里的
`msg_id` 去重**（见上文）。慢客户端的判定、出站缓冲上限、会话复核的规则都是同一份实现，
不存在"换个传输就是另一套行为"。

```text
GET /resource/sse?Authorization=<token>&clientid=<client-id>
```

什么时候用 SSE 而不是 WebSocket：

- `EventSource` 自带断线重连，前端不用自己写重连退避；
- 只认普通 HTTP 的老网关、代理能穿透，WebSocket 的 Upgrade 常被挡掉；
- 握手失败能直接回 401/403 和统一信封 —— WebSocket 只能先 accept 再发关闭帧，前端拿不到
  状态码，这是 SSE 实打实便宜的地方。

事件流的三种事件：

| 事件名 | `data` | 说明 |
|---|---|---|
| `ready` | 带 `code: "0001"` 的信封 | 连接就绪，和 WebSocket 那条是同一个契约 |
| `message` | 业务信封 `{code,msg,data}` | `send_to_user` 推的业务消息 |
| `close` | `{"code": 1008, "reason": "…"}` | 服务端结束这条连接，见下 |

`ready` 对 SSE 来说技术上是冗余的（认证失败回 401，流根本不会开，`onopen` 本来就可靠），
发它是为了让前端两种传输共用一套连接状态机——「收到 ready 才算连上」对哪种传输都成立。
给它独立的事件名而不是混进 `message`，前端的 `onmessage` 就只需要处理业务数据。

代价是**单向**：前端要给服务端发东西只能另开一个普通请求，因此也没有 `ping`/`pong`
那种双向心跳，只有服务端每 `SSE_PING_INTERVAL_SECONDS` 发一行注释。这行注释兼两个职责——
顶开反代的空闲超时，以及探出已经消失的客户端——所以它**必须小于链路上最短的那个空闲超时**
（Nginx 默认 60 秒）。

SSE 没有关闭帧，服务端单方面断流只会让 `EventSource` 自动重连、停不下来。所以关闭码改从
消息体送出去，用的是和 WebSocket 完全相同的那套码：

```text
event: close
data: {"code": 1008, "reason": "登录状态已失效"}
```

前端按 `code` 分流，语义与上面那张关闭码表一一对应：`1008` 调 `es.close()` 停止重连并跳
登录页，`4001` 换新令牌重连，`1012` / `1013` 退避后重连。

有意不发 `id:` 字段：发了它浏览器重连会带上 `Last-Event-ID`，意思是"从这条之后接着给我"，
而底层 Pub/Sub 至多一次、不留历史，服务端补不出断线期间漏掉的消息。给一个兑现不了的续传
承诺比不给更糟。

上生产必须确认反代没有缓冲事件流。服务端已经带上了 `X-Accel-Buffering: no` 和
`Cache-Control: no-transform`，Nginx 之外的网关要各自确认一次——这是 SSE 最常见的
"本地正常、生产收不到"。

### 跨源：把 SSE 放在同一个源下

**SSE 是普通 HTTP 请求，受同源策略管**；WebSocket 握手不受，两者在这一点上不一样。前端跨源
直连时，SSE 会在第一个字节到达之前被浏览器拦掉，而**同一个页面上的 WebSocket 一切正常**，
服务端日志里也只有一次正常的连接和断开——这是这套东西最难查的故障，只有前端控制台里有一行
CORS 报错。

后端**不为这个端点单独发 CORS 头**：真要跨源调这个后端，需要 CORS 的远不止 SSE，每一次 XHR
都要，那时候该装 `CORSMiddleware`，只给建流补个头是半拉子。正确的做法是让它同源：

- 开发环境走前端的 dev proxy。本仓库配套的 `ruoyi-plus-fast` 在 `vite.config.ts` 里把
  `/resource` 代理到后端，`VITE_SSE_URL` 因此写成相对路径 `/resource/sse`。同源之后浏览器
  连 `Origin` 都不发。
- 生产环境前后端由同一层反代提供，同样是相对路径。

`SSE_ALLOWED_ORIGINS` 仍然有用，但它管的是**服务端自己的 Origin 校验**（挡别的站点拿用户
凭据把流建过来），不产生任何响应头——和 `WEBSOCKET_ALLOWED_ORIGINS` 是同一回事。

| 配置项 | 默认 | 说明 |
|---|---:|---|
| `SSE_ENABLED` | `false` | 是否注册 SSE 路由 |
| `SSE_PATH` | `/resource/sse` | 建流路径 |
| `SSE_ALLOWED_ORIGINS` | `*` | 逗号分隔的 Origin；生产环境必须收窄 |
| `SSE_TOKEN_PARAM` | `Authorization` | 携带 token 的名字，请求头和查询参数共用 |
| `SSE_CLIENT_ID_PARAM` | `clientid` | 客户端标识的名字，请求头和查询参数共用 |
| `SSE_CLIENT_ID_REQUIRED` | `true` | 是否要求 clientid 与登录会话一致 |
| `SSE_SEND_TIMEOUT_SECONDS` | `10` | 单次向客户端交付消息的超时秒数 |
| `SSE_OUTBOUND_QUEUE_SIZE` | `100` | 每连接最多等待发送的消息条数 |
| `SSE_OUTBOUND_BUFFER_SIZE` | `64000` | 每连接等待发送消息的累计字节上限 |
| `SSE_AUTH_CHECK_INTERVAL_SECONDS` | `60` | 复核登录会话的间隔秒数 |
| `SSE_PING_INTERVAL_SECONDS` | `30` | 空闲时发注释行的间隔，须小于链路最短空闲超时 |
| `SSE_RETRY_MILLISECONDS` | `5000` | 告诉 `EventSource` 断线后隔多久重连 |

### 联调接口

两个传输各有一个「给自己推一条」的测试入口，请求体和响应体一样：

| 接口 | 开关 |
|---|---|
| `POST /api/v1/websocket/push` | `WEBSOCKET_ENABLED` 或 `SSE_ENABLED` 任一为真 |
| `POST /api/v1/sse/push` | `SSE_ENABLED` |

**投递本身不区分传输**——注册表是同一张，两个接口都会推给当前用户的全部在线连接。分成两个
只是为了让两个联调页各自自洽：只开了 SSE 的部署上调 `/websocket/push` 该拿到明确的 503。

正式业务不要调它们，在自己的 use case 里直接 `send_to_user`，由业务规则决定接收用户——
这两个接口只能推给调用者自己，开放任意 `user_id` 的公共推送接口是个安全洞。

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

接口上按 IP 限了 1 分钟 10 次，阈值沿用 RuoYi 的 `@RateLimiter(60s / 10 次 / IP)`：画图是
CPU 活（约 1ms/张），不限的话单个 IP 循环调用就能把 worker 占满。细节见
`app/modules/captcha/README.md`。

## 用户注册

`POST /api/v1/auth/register`（对标 RuoYi 的 `AuthController.register()`）：

```json
{ "tenant_id": "000000", "username": "alice", "password": "s3cret", "uuid": "9f2c…", "code": "AB12" }
```

```json
{ "code": "0000", "msg": "注册成功", "data": { "user_id": 3, "username": "alice" } }
```

`tenant_id` 不传落在默认租户 `000000` 下；验证码关闭时 `uuid` / `code` 不用传。
注册**不发令牌**，成功后前端跳登录页。

| 配置项 | 默认 | 说明 |
| --- | --- | --- |
| `REGISTER_ENABLED` | `false` | 开着等于允许任何人往租户里加账号，默认关闭，关着时接口直接 403。真正生效的是参数表里的 `sys.account.registerUser`，按租户配、改完立刻生效，这一条只在表里没有那个键名时兜底 |

依次校验：注册开关 → 验证码 → 租户可用且没到人数上限 → 租户内账号名没被占用。先验验证码
再查库，匿名请求就驱动不了 SQL；代价是验证码用过即作废，后面任何一步失败都要换一张新图。

账号名限字母开头的字母、数字、下划线、连字符，2-30 位。禁掉 `#` 是硬要求：用户软删除时靠
它把账号名归档成 `原名#<id>`，放开就有人能抢占归档名。密码 5-30 位，同时受 bcrypt 的 72
字节上限约束（25 个汉字就超了），两条都在 schema 层拦。

登录成功、失败、登出、注册都会记进 `sys_logininfor`（`app/modules/logininfor/`）：所有登录
方式共用 `AuthService.login` 里的一个 try/except，策略只管认人，不用各自记一遍。

连错 `AUTH_MAX_RETRY_COUNT` 次锁 `AUTH_LOCK_MINUTES` 分钟（对齐 RuoYi 的
`SysLoginService.checkLogin`），计数在 redis 里按"租户 + 这次填的身份"走，锁前会告诉用户
还剩几次、锁上会告诉他等几分钟。**图形验证码错不计数** —— 不知道密码的人也能触发它，
算进去等于给了任何人一个锁死别人账号的开关。等不及的可以让超管调
`DELETE /api/v1/auth/lockout/{identity}` 手工解，`identity` 传登录时填的那个串。

还没有的：按租户配置的注册开关。
细节和缺口见 `app/modules/auth/README.md`。

## 登录页的租户下拉框

`GET /api/v1/auth/tenant/list`（对标 RuoYi 的 `AuthController.tenantList()`），不用带令牌：

```json
{ "code": "0000", "msg": "ok",
  "data": { "tenantEnabled": true,
            "voList": [{ "tenantId": "000001", "companyName": "分公司", "domain": "branch.example.com" }] } }
```

| 配置项 | 默认 | 说明 |
| --- | --- | --- |
| `TENANT_ENABLED` | `false` | 关着时只回 `tenantEnabled: false`，前端不显示下拉框，一次库都不查 |

这个开关同时控制数据隔离：开着时才会给 ORM 查询自动补 `tenant_id` 条件、给 redis key 加租户段。
**已经装过数据的部署不要从 `true` 改回 `false`** —— 按租户隔离的接口会开始返回所有租户的数据，
而这不会有任何地方报错。

开着时按域名筛：`sys_tenant.domain` 和请求域名（先看 `Referer` 再退回 `Host`，端口去掉）
不区分大小写地比，一条都匹配不上就回全量。带着超管的令牌来则不筛，他要在别家的域名下也
进得去。挑哪几家的规则在 `app/modules/tenant/`，路由在 `app/modules/auth/`。

## 登录

`POST /api/v1/auth/login`（对标 RuoYi 的 `AuthController.login()`）：

```json
{ "userName": "alice", "password": "s3cret", "clientId": "e5cd7e48…", "grantType": "password",
  "uuid": "9f2c…", "code": "AB12", "tenantId": "000000" }
```

`clientId` 和 `grantType` **必填**，和 RuoYi `LoginBody` 一致。前者对应 `sys_client.client_id`，
一行是一个端（PC 后台、App、小程序），登录前会校验这个端存在、开通了这种授权类型、没被停用。

`grantType` 决定走哪条认证流程，目前实现了 `password`、`email` 和 `sms`：

```json
{ "grantType": "email", "clientId": "e5cd7e48…", "email": "alice@example.com", "emailCode": "123456" }
{ "grantType": "sms", "clientId": "e5cd7e48…", "phone": "13800138000", "smsCode": "123456" }
```

两种验证码登录都先调发码接口（`POST /api/v1/auth/email/code` 或 `/auth/sms/code`）拿码，
只发给注册过的地址和号码，没注册也回成功，免得它变成一个不要凭据的枚举接口。PC 端的
`grant_type` 由迁移 `b7e41c9a2f08` 补上了这两种，直接可用；手机号登录还要求账号的
`sys_user.phonenumber` 有值，种子数据没填。

**手机验证码不需要短信服务商也能跑**：默认的 `SMS_PROVIDER=log` 把码写进服务端 warning
日志而不是真发出去，整条登录路径是真的。生产环境必须换成真实通道，接法见
`app/infra/sms/__init__.py`。

请求体是按 `grantType` 分派的可辨识联合，每种方式各自声明必填字段，不认识的类型直接 422 ——
支持哪几种没有第二处清单，OpenAPI 里也是带 `discriminator` 的 `oneOf`。认人那一步在
`app/modules/auth/strategies/` 的策略注册表里，加一种登录方式不用改 `AuthService`，
四步流程写在 `app/modules/auth/README.md`。

```json
{ "code": "0000", "msg": "登录成功",
  "data": { "token": "xY3…", "refreshToken": "pQ7…", "expiresIn": 1800, "refreshExpiresIn": 604800 } }
```

两个 `expiresIn` 是秒，客户端据此提前续签，不用等一次 401 才知道令牌过期了。RuoYi 的
`LoginVo` 另有 `client_id` / `openid` / `scope` 三个字段，这里没有：`client_id` 是请求里带上来
的，原样回给调用方它自己没有新信息；`openid` 要第三方登录，本项目没有；`scope` 在 RuoYi 里
也从没被赋过值。理由逐条列在 `app/modules/auth/README.md`。

之后每个请求带 `Authorization: Bearer <token>`。配套的接口：

| 接口 | 说明 |
| --- | --- |
| `GET /api/v1/system/user/getInfo` | 当前登录用户，包含 `user`、`roles` 和 `permissions` |
| `POST /api/v1/auth/refreshToken` | 传 `{ "refreshToken": "…" }`，换一对新的 |
| `POST /api/v1/auth/logout` | 两张令牌一起作废 |
| `POST /api/v1/auth/email/code` | 传 `{ "email": "…" }`，发一个登录验证码，同一地址 60 秒内只发一封 |
| `POST /api/v1/auth/sms/code` | 传 `{ "phone": "…" }`，发一个登录验证码，同一号码 60 秒内只发一条 |
| `GET /api/v1/auth/online` | 我的在线设备，最近登录的在前，`isCurrent` 标出本机 |
| `DELETE /api/v1/auth/online/others` | 下线除本机外的所有设备，返回下线了几台 |
| `DELETE /api/v1/auth/online/{token_id}` | 下线指定设备 |
| `GET /api/v1/auth/online/all` | 本租户全部在线会话，分页 + `ipaddr` / `userName` 筛选，需要 `monitor:online:list` |
| `GET /api/v1/auth/online/user/{user_id}` | 某个账号的在线设备，需要 `monitor:online:list` |
| `DELETE /api/v1/auth/online/user/{user_id}` | 强退某个账号，需要 `monitor:online:batchLogout` |

**这几个接口的字段名和路径是驼峰**，对齐前端 skyroc-admin 的 `Api.Auth` 和 `AUTH_URLS`：
它把登录表单对象直接发过来，也直接按 `token` / `refreshToken` / `userId` 取值，中间没有大小写
转换。注册接口是蛇形，对齐的是 RuoYi `RegisterBody`，两套刻意不统一 —— 改哪一边都是单方面
破坏一个已经在用的调用方。

| 配置项 | 默认 | 说明 |
| --- | --- | --- |
| `AUTH_ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | 访问令牌有效期。**兜底值**，实际按 `sys_client.active_timeout` |
| `AUTH_REFRESH_TOKEN_EXPIRE_DAYS` | `7` | 多久不打开系统要重新输密码。**兜底值**，实际按 `sys_client.timeout` |
| `AUTH_MAX_DEVICES` | `0` | 一个账号最多同时登几台，超了挤掉最早的。`0` 不限，`1` 就是"顶号" |
| `AUTH_EXCLUSIVE_DEVICE_TYPE` | `false` | 同端互斥：同一种 `deviceType` 上新登录顶掉旧的，手机和电脑并存 |
| `AUTH_TRACK_LAST_SEEN` | `true` | 在线列表显示"最近活跃时间"。**开着时每个鉴权请求多写一次 redis** |
| `AUTH_IDLE_TIMEOUT_MINUTES` | `0` | 闲置多久算下线，`0` 不判。开了要同时开 `AUTH_TRACK_LAST_SEEN`，否则启动报错 |

**两张令牌的有效期按端配。** 短令牌读 `sys_client.active_timeout`，长令牌读 `sys_client.timeout`
（`-1` 表示不限），上面那两个环境变量只在拿不到端时兜底——种子值和它们的默认值一样，所以默认
行为不变。要改有效期，改的是客户端管理里的那一行，不是环境变量；改完只对之后的**新登录**生效。
闲置超时是另一回事，只有全局一份。

令牌是随机串不是 JWT，服务端存着才算数，所以登出和封号删一个 key 就立刻生效；redis 里存的
是它的 sha256，dump 出去也登不进来。刷新令牌一次性，用过即作废并连带作废旧的访问令牌。

前端要靠业务码分岔，这三种不能串号：令牌过期给 `9999`（自动续签并重放），令牌不认识或已
登出给 `8888`（跳登录页），**续签失败也给 `8888`** —— 给 9999 的话前端会拿它去续签，
而失败的正是续签接口本身，自己触发自己会无限重试。`tests/core/test_codes.py` 有一条精确
名单盯着这几个码没被业务错误占用。

依次校验：验证码 → 租户可用 → 账号密码。账号不存在和密码错误抛同一个异常、同一句文案，
分开就等于对外提供了一个枚举账号名的接口；查无此人时也真算一次哈希，否则掐响应时间就能
把注册过的账号筛出来。

**多端登录和秒踢。** 每次登录是一台独立的设备，用户能列出自己的在线设备（IP、归属地、
浏览器、登录时间、最近活跃）、把其中任意一台立刻下线——不用等访问令牌过期，下一个请求就
已经不认了。踢人靠 sid 反查出那两张令牌摘要直接删掉，所以**普通请求的开销一点没变**：还是
一次 redis 读，查不到就是 401。这是选不透明令牌换来的，JWT 那条路上访问令牌本身撤不掉，
只能让每个请求都去查一次"这台还在吗"，等于把省下来的那次 redis 又付回去，还多一套黑名单
要维护。

管理端有全站在线列表（`GET /auth/online/all`，分页 + 按 IP / 账号筛）和强退
（`DELETE /auth/online/user/{user_id}`，用例是 `AuthService.kick_user`——用户模块以后加
"停用账号"时调它一次，停用就是立刻生效的）。会话只在**登录成功**之后才写进 redis，失败的
登录只留一条登录日志。

对照 RuoYi 的同一张在线列表：它用 `KEYS online_tokens:*` 找会话（阻塞 redis 单线程）、逐个
GET、不分页，而且 `tokenId` 返回的是 **token 明文**——看得到列表就等于拿到所有人的登录态。
这里三样都反过来：ZSET 索引 + 两次 MGET + 分页，`tokenId` 是 sid，只能用来踢人。

登录按 IP 限流，连续输错密码还会触发账号锁定。授权与会话管理见
[认证模块](../app/modules/auth/README.md)。

## 接口传输加解密

给个别接口（登录、改密码、实名信息提交）加一层传输加密，让密码这类内容不以明文出现在
浏览器 devtools、网关访问日志和抓包里。

```python
from fastapi import APIRouter

from app.core.crypto import CryptoRoute, api_encrypt

router = APIRouter(route_class=CryptoRoute)


@router.post("/login")
@api_encrypt()
async def login(payload: LoginRequest) -> R[LoginResponse]: ...
```

和 `OperLogRoute` 一样，`route_class` 不从父路由继承，每个 router 都要自己声明。两者可以
叠加，`CryptoRoute` 要放在前面，否则操作日志记到的是一段 base64：

```python
class SecureRoute(CryptoRoute, OperLogRoute): ...
```

登录、注册和部分管理接口都要求加密请求。前面的 JSON 示例展示的是加密前的数据。
`API_CRYPTO_PRIVATE_KEY` 必填。用 `uv run python -m scripts.init_env --public-key` 查看配套公钥。
客户端可参考 [Python 示例](../tests/encrypted_client.py) 和 [加密实现](../app/core/crypto/envelope.py)。

**先想清楚它挡的是什么。** 公钥在前端 JS 里，AES 密钥也是前端生成的，攻击者照样能构造出
合法密文。它挡的是明文落到日志和抓包里，不是主动攻击——**别把它当成认证或授权的替代**。

### 报文格式

两层信封，RSA 只用来传一次性 AES 密钥：

```
请求头  X-Encrypt-Key: base64( RSA-OAEP-SHA256(服务端公钥, aesKey) )
请求体  base64( nonce(12B) || AES-256-GCM(aesKey, 明文 JSON) )
```

响应加密（`@api_encrypt(response=True)`）方向相反，用配置里的 `API_CRYPTO_PUBLIC_KEY`
加密，前端拿配对的私钥解。

前端用浏览器原生 WebCrypto 就能实现，不需要引 crypto-js：

```js
const aesKey = crypto.getRandomValues(new Uint8Array(32));
const nonce  = crypto.getRandomValues(new Uint8Array(12));
const key    = await crypto.subtle.importKey('raw', aesKey, 'AES-GCM', false, ['encrypt']);
const ct     = await crypto.subtle.encrypt({ name: 'AES-GCM', iv: nonce }, key, body);
// header = base64(RSA-OAEP 加密 aesKey), body = base64(nonce ‖ ct)
```

**这套报文和 RuoYi 的不兼容**，前端不能直接照抄 RuoYi 的实现。RuoYi 用的是 AES/ECB：
相同明文出相同密文，而且密文被改也照样能解出一段垃圾，业务代码分辨不了。GCM 两个问题都
没有，代价只是前端要重写十几行。

### 配置

| 配置项 | 说明 |
| --- | --- |
| `API_CRYPTO_HEADER` | 密钥头的名字，和前端约定的契约，改要两边一起改 |
| `API_CRYPTO_PRIVATE_KEY` | 解请求用的 RSA 私钥（PEM，换行写成 `\n`），前端持有配对公钥 |
| `API_CRYPTO_PUBLIC_KEY` | 加密响应用的 RSA 公钥，前端持有配对私钥。**和上面不是一对** |

```bash
uv run python -m scripts.init_env              # 只在 .env 尚不存在时初始化
uv run python -m scripts.init_env --public-key # 仅导出请求加密公钥
```

### 约定与已知缺口

- **只有标了 `@api_encrypt` 的接口参与**。没标的接口带上密钥头也不会被解密——这一点和
  RuoYi 相反，它是全局 filter，任何 PUT/POST 带上头都会走解密路径。
- **标了却没配密钥，应用直接启动失败。** 一个"必须加密"却在收明文的接口，从响应上是看不出
  来的，所以宁可起不来。RuoYi 那个 `api-decrypt.enabled=false` 会让强制加密无声消失。
- **默认只加密请求，不加密响应。** 返回值加密会让线上抓包排查失去手段，要按接口单独开。
- **异常响应不加密。** 异常处理器跑在路由之外，`CryptoRoute` 看不到它产生的响应。所以错误
  信封始终是明文，别在错误文案里放敏感内容（本来也不该放，见「异常映射」）。
- **前端要读响应头就得配 CORS。** 跨域时在 `CORSMiddleware` 的 `expose_headers` 里加上
  `X-Encrypt-Key`，不然浏览器读不到它。这里不替 CORS 中间件下决定。
- 加密逻辑本身在 `app/core/crypto/envelope.py`，不依赖框架也不读配置，可以单独拿去用。

## 邮件发送

```python
from app.infra.mail import Attachment, MailAccount, get_mailer

message_id = await get_mailer().send(
    to=["someone@example.com"],
    subject="验证码",
    text="您的验证码是 123456，5 分钟内有效。",  # 纯文本正文，必填
    html="<p>您的验证码是 <b>123456</b></p>",  # 可选，带上就是双版本
    attachments=[Attachment("报表.xlsx", xlsx_bytes)],
    account=MailAccount(user="sales@example.com", password="授权码"),  # 可选，按次换发件邮箱
)
```

接口里用 `MailerDep`，非请求场景（定时任务、CLI）用 `get_mailer()` 单例。

**返回值是这封信的 Message-ID，请记进业务日志。** 用户报"没收到"时，凭它能在本模块日志、
服务商投递记录和退信报文里定位到同一封信；只有时间戳和收件人是对不准的。

### 几个不显眼但影响投递的地方

- **自动补 `Date` 和 `Message-ID`。** RFC 5322 里 `Date` 必填，两者标准库和 aiosmtplib 都不
  会替你加。正经邮件客户端都加，不加的基本只有脚本群发，于是"两者皆无"成了反垃圾引擎很强
  的负面特征。`Message-ID` 的域名取发件地址的，不用 `make_msgid` 默认的本机 hostname
  （容器里那是一串随机 ID，和发件域对不上同样扣分）。
- **`text` 是必填参数，`html` 才是可选的。** 只有 `text/html` 的信在纯文本客户端里是空白，
  反垃圾评分也扣。把纯文本设成必填，"忘了写纯文本版"在类型上就不成立。
- **附件总大小超 `MAIL_ATTACHMENT_MAX_SIZE`（默认 `10MiB`）当场拒**，抛 `MailMessageError`（400）。
  拦在拼信之前：附件在信里是 base64，编完比原始字节大三分之一，两份副本会同时占着内存；
  而服务商的大小限制要等整封信传上去才以退信告知，那时候带宽和等待都花掉了。
- **`MAIL_SSL` 和 `MAIL_STARTTLS` 同时开会在启动时报错**，不是等发第一封信才炸。
- **两个都关时仍会机会性升级到 STARTTLS**（只要服务器支持）。传给 aiosmtplib 的是 `None`
  而不是 `False`，后者是"明确禁止升级"，会让 25 端口上的账号密码走明文。

### HTML 正文写在业务模块里

`app/infra/mail/` 只管怎么把信送出去，文案和模板跟着写这封信的模块走。现成的范例是
`app/modules/emailcode/`：`mail.py` 定主题和两份正文，`templates/verify_code.html` 是
Jinja2 模板（autoescape 开着，变量 `code` / `expire_minutes`）。改文案和配色只动模板。

模板引擎也建在那个模块里，因为只有它发 HTML 邮件。第二个模块要发时，把那个 `Environment`
提到公共位置，模板文件仍然各自留在自己的模块里。

邮件 HTML 和网页 HTML 有一处要命的差别：客户端会剥掉 `<style>` 标签，也不认 flex 和 grid，
所以布局用 `<table>`、样式一律内联。

### 按次换发件账号

`MailAccount` 是不可变值对象，每次发信现构造，不去改共享配置，并发和连发都不会串味。
回落规则有两条，都是为了不让 `From` 和 SMTP 登录身份对不上（多数服务商会以伪造发件人拒收）：

- 账号和密码作为一对整体覆盖。只换 `user` 却沿用配置里的密码，登录必然失败，而 SMTP 的认证
  错误看不出是哪一半配错了。
- `from_addr` 空缺时先回落到本次的 `user`，再考虑 `MAIL_FROM`。只传账号密码换邮箱发信是最
  常见的用法，此时信上署名必须跟着换。

只能换身份，换 SMTP 服务器请另建一个 `Mailer`。

### 异常按"重试有没有用"分三类

| 异常 | 对外 | 什么时候 |
| --- | --- | --- |
| `MailConfigError` | 500 | 没启用、TLS 开关冲突、认证失败。要人改配置 |
| `MailMessageError` | 400 | 标题带换行、地址不合法、收件人被服务器拒绝。重发一样 |
| `MailDeliveryError` | 503 + `Retry-After` | 连不上、超时、对方限流。稍后重试通常能成 |

SMTP 自己的异常层级按协议阶段分（连接、认证、命令响应），映射不到这个问题上，所以发信时会
翻译一遍。认不出的异常原样上抛，不会被包成 `MailDeliveryError` —— 那样会让调用方以为重试
有用，也把真正的 bug 藏进一个看起来正常的 503。

### 测试怎么塞假的

配置和 transport 都从构造参数进来，不在方法里读全局 settings：

```python
Mailer(MailConfig(host="smtp.example.com", user="ops@example.com"), transport=FakeTransport())
```

单测因此不用起 SMTP 服务器，也不会因为对方限流而随机失败。将来要按租户用不同的 SMTP，
每个租户建一个 `Mailer` 即可。

### 配置与已知缺口

| 配置项 | 默认 | 说明 |
| --- | --- | --- |
| `MAIL_ENABLED` | `false` | 关着时调用发信抛错，不静默丢弃 |
| `MAIL_HOST` / `MAIL_PORT` | - / `465` | 465 配 SSL，587 配 STARTTLS |
| `MAIL_USER` / `MAIL_PASSWORD` | 空 | 多数服务商这里填授权码。留空表示服务器不需要认证 |
| `MAIL_FROM` | 空 | 留空回落到 `MAIL_USER`，可写成 `客服 <no-reply@example.com>` |
| `MAIL_TIMEOUT` | `10` | 发信在请求里同步等待，调大会把连接池占死 |

不支持 Bcc 和 Reply-To；失败不重试（在请求里 sleep 重试只会让超时问题更糟，要重试请挂后台
队列）；模板渲染由调用方自己做；每次发信新建连接，不复用。

## 短信发送

```python
from app.infra.sms import get_sms_sender

receipt = await get_sms_sender().send(
    to="13800138000",
    template_id="SMS_123456",  # 服务商那边报备过的模板号
    params={"code": "123456"},  # 模板变量
)
```

接口里用 `SmsSenderDep`，非请求场景用 `get_sms_sender()` 单例。签名是账号级的，跟着
`SMS_SIGN_NAME` 走，不用每次传 —— 每次传的话迟早有一处和报备的对不上。

收模板号加变量而不是一整段文本，是因为国内短信按模板计费也按模板报备。接 Twilio 这类自由
文本服务商时，由那个 transport 自己拿 `params` 渲染正文。

### 没有短信服务商时也能把登录跑通

默认通道 `LogTransport` 不往外发，把这条短信写进 warning 日志：

```
WARNING app.infra.sms.client 短信未真实发送（SMS_PROVIDER=log）receipt=… 手机号=13800138000 模板=(未配置) 变量={'code': '123456'}
```

发码、存码、验码、发令牌整条路径都是真的，只有最后一跳没出机器，所以手机验证码登录在拿到
签名和模板号之前就能开发和联调。

**这条通道不能上生产**：验证码是明文进日志的，谁能读日志谁就能登录任何账号。用 warning 级别
正是为了让它在生产日志里刺眼。它也不做静默丢弃——什么都不打印的话，开发时会以为"发出去了
只是没收到"。

### 换成真实服务商

新建一个实现 `SmsTransport` 的模块（`app/infra/sms/tencent.py` 之类），把服务商的错误码翻译
成下面三类异常，再到 `client.py` 的 `_build_transport` 加一个分支。`app/modules/smscode/` 和
`app/modules/auth/` 一行不用改，切换只是 `SMS_PROVIDER` 换个值。

认不出的 `SMS_PROVIDER` 在**启动时**就抛，不会悄悄回落到 `log` —— 那等于生产环境以为在发
短信，实际只在往日志里写验证码。

腾讯云、阿里云这类云服务商的 API 都要用 `SecretId`/`SecretKey` 签名，`SdkAppId` 和模板号不是
凭据、替代不了它们。生产上应该用只授短信权限的子账号密钥，主账号密钥泄漏等于整个云账号被
接管。

### 异常按"重试有没有用"分三类

| 异常 | 对外 | 什么时候 |
| --- | --- | --- |
| `SmsConfigError` | 500 | 没启用、provider 认不出、密钥或模板没配。要人改配置 |
| `SmsMessageError` | 400 | 号码位数不对、模板变量缺失或超长。重发一样 |
| `SmsDeliveryError` | 503 + `Retry-After` | 连不上服务商、对方限流。稍后重试通常能成 |

各家服务商的错误码体系互不相同，映射不到这个问题上，所以由各自的 transport 翻译。认不出的
异常原样上抛，理由同邮件。

### 配置与已知缺口

| 配置项 | 默认 | 说明 |
| --- | --- | --- |
| `SMS_ENABLED` | `true` | 默认通道不需要任何服务商账号，所以默认开着 |
| `SMS_PROVIDER` | `log` | **生产必须换掉**，log 通道只把验证码写进日志 |
| `SMS_SIGN_NAME` | 空 | 已报备的短信签名，log 通道用不上 |
| `SMS_LOGIN_TEMPLATE_ID` | 空 | 登录验证码的模板号，属于 `smscode` 模块的配置 |

手机号只校验国内 11 位格式；失败不重试；不查发送状态回执；不支持群发；没有发送记录表
（出账单纠纷时只能翻日志）。

## Excel 导入导出

`app/core/excel/` 只做表格的编解码，不认识任何业务概念。列声明挂在 Pydantic 行模型的字段上，
导出和导入读同一份：

```python
class UserRow(BaseModel):
    user_id: Annotated[int, Column("用户序号", width=10)]
    username: Annotated[str, Column("登录名称")]
    created_at: Annotated[datetime, Column("创建时间", fmt="yyyy-mm-dd hh:mm:ss")]
```

表头文案就是契约。用户手上填好的老模板按它匹配列，改一个字这些文件全部报缺列，所以行模型
跟着接口版本走，放模块的 `api/v1/schemas/`。

### 导出：一次一页，整张表不进内存

```python
async with open_workbook(UserRow, sheet_name="用户数据") as writer:
    async for page in service.iter_pages(query):
        await writer.add(page)
return xlsx_response(writer.path, "用户数据.xlsx")
```

xlsxwriter 开着 `constant_memory`，写完一行就刷进磁盘上的临时文件，内存不随行数涨。每批写入
丢进工作线程，几万行的序列化不会把事件循环卡住。上下文管理器正常退出收尾，出异常删掉临时
文件；文件本身活到响应发完，由 `xlsx_response` 的后台任务删。

数据行超过 1048575 自动滚到下一个 sheet（`用户数据(2)`），表头重写一遍。撞上 Excel 这个硬上限
写出来的文件是坏的。

值一律按类型写（`write_string` / `write_number`），不用泛型的 `write()`：后者见到 `=` 开头的
字符串会当公式写进去，用户昵称叫 `=cmd|'/c calc'!A1` 就是一次公式注入，中招的是打开这个导出
文件的人。

### 导入：逐行校验，错一行不影响其余

```python
async for batch in read_batches(path, UserRow):
    await service.save(batch.rows)  # Row.number 是 Excel 里的真实行号
    failures.extend(batch.errors)  # RowError(number, message)
```

单行校验失败收进 `batch.errors` 不抛异常。一个格子填错就中断整批导入，用户得反复上传才能找齐
所有错。只有整文件级的问题才抛：读不出来、缺列、超行数上限。

按表头文案匹配列而不是列序号，用户挪了一列的位置不会把数据导错。表头之前和数据中间的空行都
跳过。错误信息里报的是表头文案不是字段名，用户才知道去看哪一列。

读侧用 python-calamine，顺带认 `.xls` / `.xlsb` / `.ods`，老版本 Office 存出来的文件不用先让
用户另存。

要拿运行期数据才能判对错的列（字典文案这类）靠 `context=` 传进 Pydantic 的校验上下文，
行模型的 validator 用 `info.context` 取。现成的例子是 `app/modules/user/`：性别和状态在文件里
是"男 / 正常"，在校验阶段就翻回 `0` / `1`，翻不出来的当场变成这一行的错误。

### 两个依赖各管一头

| 依赖 | 干什么 |
| --- | --- |
| XlsxWriter | 所有写：导出、导入模板、列宽和日期格式 |
| python-calamine | 所有读：导入解析、`.xls` 系列兼容、惰性逐行 |

职责零重叠，同一件事不会有两种做法。不引 openpyxl（读写都被这两个覆盖）、不引 pandas /
fastexcel（出口是 DataFrame，拿不到逐行原始值，做不了"第 37 行 手机号格式不对"）。

### 配置与已知缺口

| 配置项 | 默认 | 说明 |
| --- | --- | --- |
| `EXCEL_EXPORT_MAX_ROWS` | `100000` | 超了抛 `ExcelTooManyRows`，不静默截断 |
| `EXCEL_IMPORT_MAX_ROWS` | `10000` | 导入要逐行落库，行数决定这个请求占着连接多久 |
| `EXCEL_IMPORT_MAX_SIZE` | `10MiB` | 上传文件大小上限，在解析之前拦 |
| `EXCEL_TMP_DIR` | 空 | 导出临时文件放哪。容器里 `/tmp` 常是很小的 tmpfs |

- **超大导出（几十万行以上）没有通道。** 撞到 `EXCEL_EXPORT_MAX_ROWS` 只会报错并提示改用
  CSV，而 CSV 导出还没写。真需要时加 `core/excel/csv.py`，标准库 `csv` + 异步生成器，不用新依赖。
- **导入模板没有下拉框。** `Column` 只有表头、列宽、格式三样，做数据验证要先给它加 `options`。
- **上传文件的大小限制在接口层卡**（`EXCEL_IMPORT_MAX_SIZE`），这一层只管解析。没有
  `content-length` 的分块上传拦不住，那种只能靠行数上限兜。
- 字典值的翻译（`0` → `男`）不在这层做，行模型组装出来时就该是成文的字符串。core 反查字典等于
  让它依赖业务模块。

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
| `RateLimited`（接口限流） | 429 | 请求过于频繁，请稍后再试 | 窗口剩余秒数 |

最后一行的秒数不在映射表里：还要等多久取决于这次请求打在窗口的哪个位置。这类异常自己算好
挂在实例的 `retry_after_seconds` 上，盖掉表里的固定值（验证码冷却的两个 `TooFrequent`
同理）。表里那个固定值适合"服务暂时不可用，5 秒后再试"这种一类异常共用一个数的场景。

503 和 500 的分界是**重试有没有用**：连不上、抢不到锁是瞬时状态，值得重试并给 `Retry-After`；
`WRONGTYPE` 这种是代码写错了，让客户端重试只会放大压力。

**响应体永远是固定文案，不带原始异常信息。** redis 的报错会带上内网地址和端口
（实测 `Error connecting to redis-master.internal:6379.`），泄漏出去等于免费提供内网拓扑。
完整异常带堆栈写进 `app.api.exception_handlers` logger。

新增映射改 `app/core/exceptions.py` 的 `ERROR_MAPPINGS` 一处即可，`register_exception_handlers`
会自动注册。**没登记的异常也会套上信封**（500 + `"服务内部错误"`），完整堆栈只进日志。

这不会把 bug 藏起来：starlette 的 `ServerErrorMiddleware` 在处理器把响应发出去之后仍然会
重新抛出异常，uvicorn 照常打栈、APM 照常上报。反过来不套信封的代价出现在最要命的时候 ——
服务真崩了，客户端拿到的是纯文本 `Internal Server Error`，前端拦截器解析不出 `code`，
弹给用户的是"网络异常"而不是"服务内部错误"。

`APP_DEBUG=true` 时 starlette 那一层会绕过处理器直接返回 traceback 页面，**生产环境必须
关掉**，否则内网路径和源码片段会直接回给客户端。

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
uv run ruff check app tests scripts
uv run ruff format --check .
uv run lint-imports
uv run mypy app
```

初始化步骤见[快速启动](../README.md#快速启动)。
