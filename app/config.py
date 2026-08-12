from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import ByteSize, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# 大小类配置项的类型：`64MiB`、`500KB`、纯字节数都认，读出来是 int（`ByteSize` 是它的子类），
# 想打给人看用 `.human_readable()`。带上单位的好处是配 1GiB 不用心算 1024，也不用在使用点
# 手工乘 1024 * 1024。
#
# 单位按 SI 解析：**`MB` 是 10^6，`MiB` 才是 1024^2**。Spring 的 DataSize 相反，它把 `MB`
# 当 2^20，所以从 RuoYi 的 `max-file-size: 10MB` 照抄过来会小 4.86%。本文件的默认值一律
# 写 MiB，配置文件里也建议这么写。
type ByteSizeSetting = ByteSize


class Settings(BaseSettings):
    app_name: str = "skroc-fast"
    app_env: str = "development"
    app_debug: bool = False
    api_prefix: str = "/api"

    # 本项目 `app.*` 日志的级别。
    #
    # `uvicorn --log-level` 管不到这一档：它只配 `uvicorn.*` 那几个 logger，业务日志的级别
    # 由这里说了算。
    #
    # 配成 DEBUG 等于宣告"我正在排查"，另外两件事跟着变：第三方库（redis、httpx…）从
    # WARNING 放到 INFO，每条日志再带上文件、函数、行号。后者要走一遍调用栈，所以只在这一档加。
    #
    # DEBUG 还会打出 WebSocket 心跳、redis 回环跳过这类每条连接每几十秒一次的细节，只在本地
    # 排查用；生产开着会把真正的故障淹掉。SQL 始终是独立开关，见 `database_echo`。
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "DEBUG"

    # 日志输出成一行 JSON 还是给人看的彩色文本。默认关，本地跑起来就是可读的。
    #
    # 生产环境应该打开：日志里带的是 user_id、order_id 这类结构化字段，采集器解析 JSON 之后
    # 才能按字段查，否则只能对着整行文本写正则。
    log_json: bool = False

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: object) -> object:
        # 允许 LOG_LEVEL=debug 这种写法，不然大小写写错要在启动时才炸
        return value.upper() if isinstance(value, str) else value

    # 每个 HTTP 请求出两行日志："请求开始"（接口、来源 IP、脱敏后的 query）和"请求完成"
    # （再加状态码和耗时），靠 request_id 配对。端点卡住不返回时只有开始那行。
    # 默认开：查询接口不进操作日志，关掉之后那一半流量在系统里没有任何痕迹。
    # 前面挂的网关已经在记同样的东西时可以关，日志量能减一半以上。
    access_log_enabled: bool = True
    # 超过这个毫秒数的请求升到 WARNING。1000 是"用户已经感觉到卡了"的量级，够把慢接口
    # 捞出来又不至于满屏告警。导出、批量导入这类接口天然慢，调大之前先确认不是把它们和
    # 真正的慢查询一起盖掉了。
    access_log_slow_ms: int = Field(default=1000, ge=1)

    # 请求体的全局上限，超了直接 413，不等接口层判。兜的是没人管的入口和恶意请求 ——
    # 各上传接口自己的上限是业务约束，给的是"文件太大请拆分"这类具体文案，那些不受影响。
    #
    # 默认 64MiB：比最大的单项上限（OSS 的 50MiB）留出 multipart 边界和其余字段的余量。
    # 它必须大于所有单项上限，否则那些配置会静默失效，见下面那条启动检查。
    #
    # 这一层省的是磁盘和内存，不是带宽：拒绝时数据已经过了网卡。要让大请求根本不进机器，
    # 反代上还得配 client_max_body_size。
    max_request_body_size: ByteSizeSetting = Field(default="64MiB", validate_default=True, gt=0)

    # 驱动固定 asyncmy（异步）。charset 必须是 utf8mb4：MySQL 的 utf8 只有 3 字节，
    # 存 emoji 和部分生僻字会直接报错。
    database_url: str = "mysql+asyncmy://root:123456@localhost:3306/skyroc?charset=utf8mb4"
    # 打印所有 SQL 及其参数。只在本地排查用，生产开等于把明文参数全写进日志。
    #
    # 它调的是 `sqlalchemy.engine` 的日志级别，不是引擎的 echo 参数，所以 SQL 和别的日志
    # 同一个格式、同一条链路，还带得上 request_id——能按一次请求把它执行过的语句全捞出来。
    # `LOG_LEVEL=DEBUG` 不会顺带打开它。
    database_echo: bool = False
    database_pool_size: int = 10
    database_max_overflow: int = 20
    database_pool_timeout: float = 30.0
    # 连接回收周期（秒），必须小于 MySQL 服务端的 wait_timeout（默认 28800）。服务端单方面
    # 断开空闲连接后，池里的死连接会以 "Lost connection" 打到业务上，且只在低峰期复现。
    database_pool_recycle: int = 3600

    redis_url: str = "redis://localhost:6379/0"
    # 所有 redis key 的统一前缀，留空则不加前缀
    redis_prefix: str = "skroc"
    redis_decode_responses: bool = True

    # WebSocket。关闭时不注册路由，也不启动 Redis 订阅任务。
    websocket_enabled: bool = False
    websocket_path: str = "/resource/websocket"
    # 逗号分隔；"*" 表示允许任意 Origin。生产环境应配置为实际前端地址。
    websocket_allowed_origins: str = "*"
    # 下面两个名字请求头和查询参数共用：浏览器的 WebSocket API 设不了请求头，只能走查询
    # 参数；非浏览器客户端两种都行。查询参数区分大小写，前端用哪种写法这里就得填哪种。
    websocket_token_param: str = "Authorization"
    websocket_client_id_param: str = "clientid"
    websocket_client_id_required: bool = True
    websocket_max_message_size: int = Field(default=64_000, ge=1)
    # 对齐 RuoYi ConcurrentWebSocketSessionDecorator：单次发送最多等待 10 秒。
    websocket_send_timeout_seconds: float = Field(default=10.0, gt=0)
    # 慢客户端的待发送消息按条数和总字节双重限制，任一超限即关闭该连接。
    websocket_outbound_queue_size: int = Field(default=100, ge=1)
    websocket_outbound_buffer_size: int = Field(default=64_000, ge=1)
    # 长连接期间定期重查 Redis 会话，登出、续签换 token、封号导致的令牌失效才能及时断开。
    websocket_auth_check_interval_seconds: float = Field(default=60.0, gt=0)

    # 通知模块的后台任务。关闭时 relay 不启动，任务行仍然照常写进 sys_notify_task ——
    # 打开之后它们会被领走执行，不会因为关过一段时间而丢。
    #
    # taskqueue_broker 关掉时用 taskiq 的 InMemoryBroker：任务同步执行，不需要真的起
    # Redis Stream。测试和单机开发用，生产必须打开 —— 同步执行会把扇出的耗时算进请求里。
    # 默认关，和 websocket_enabled / sse_enabled 一个道理：打开它意味着启动时要真的连一次
    # Redis（租雪花机器号），而"建连接池"和"真连上"是两件事 —— 项目其余地方在 lifespan 里
    # 只做前者。各环境自己决定开不开。
    notify_enabled: bool = False
    taskqueue_enabled: bool = True
    # relay 空转时的轮询间隔（秒）。1 秒对定时公告、折叠冲刷、退避重试都够，
    # 别追求更准：走索引的 SELECT ... LIMIT 在空扫时几乎零开销。
    notify_relay_interval: float = 1.0
    # relay 一次领多少任务
    notify_relay_batch: int = 50
    # sent 状态多久算卡死。必须大于最长任务的执行时间（大受众扇出可能几分钟），
    # 否则正在跑的任务会被重复投递。
    #
    # 它同时决定回收多久跑一次：取它的一半，也就是一行卡住之后最多再等这么久会被捞回来。
    # 回收不跟着领取每秒跑，那样等于为了找"十分钟后才可能出现"的行每秒写一次库。
    notify_stuck_after_seconds: int = 600

    # SSE。和 WebSocket 共用连接注册表和跨实例转发，业务侧发消息不区分两者，只是多一种
    # 前端接消息的方式：EventSource 自带断线重连，也能穿透只认普通 HTTP 的老网关。
    sse_enabled: bool = False
    sse_path: str = "/resource/sse"
    sse_allowed_origins: str = "*"
    # EventSource 设不了请求头，浏览器端只能走查询参数；非浏览器客户端两种都行。
    sse_token_param: str = "Authorization"
    sse_client_id_param: str = "clientid"
    sse_client_id_required: bool = True
    sse_send_timeout_seconds: float = Field(default=10.0, gt=0)
    sse_outbound_queue_size: int = Field(default=100, ge=1)
    sse_outbound_buffer_size: int = Field(default=64_000, ge=1)
    sse_auth_check_interval_seconds: float = Field(default=60.0, gt=0)
    # 空闲时多久发一行注释。它同时兼两个职责：顶开反代的空闲超时（Nginx 默认 60 秒），
    # 以及探出已经消失的客户端 —— SSE 是单向的，不写点东西出去就永远不知道对面还在不在。
    # 因此这个值必须小于链路上最短的那个空闲超时。
    sse_ping_interval_seconds: float = Field(default=30.0, gt=0)
    # 告诉 EventSource 断线后隔多久重连（毫秒）。浏览器默认约 3 秒，调大可以削平服务端
    # 重启时的重连尖峰。
    sse_retry_milliseconds: int = Field(default=5_000, ge=0)

    # WebSocket 和 SSE 共用的跨实例转发。多 worker / 多实例必须开启：连接只存在于建立它的
    # 那个进程里，不转发的话别的进程推的消息这边收不到。
    # 单进程也可以开着；发布消息带实例 ID，本实例收到自己发布的消息时会忽略，避免重复推送。
    realtime_redis_enabled: bool = True
    realtime_redis_channel: str = "global:websocket"

    # 取客户端 IP 时是否信任 X-Forwarded-For。该头客户端可伪造，只有确认前面挂了会覆写它的
    # 可信代理时才打开，否则审计日志里的 IP 不可信，按 IP 的限流也能被换个头绕开。
    # 操作日志和接口限流共用这一个判断，两处必须一致：一处信一处不信的话，日志记下的 IP
    # 和限流拦的 IP 不是同一个东西，出事时对不上。
    #
    # 它同时决定认不认调用方带来的 X-Request-ID。关着时每次请求都自己发一个新 id，开着才
    # 沿用网关那个（形状不合法的照样丢掉重发），多个服务的日志因此能串成一条链。
    trust_proxy: bool = False

    # 公网 IP 的归属地库（ip2region 的 xdb 文件）放在哪。**两个都留空就是用仓库自带的那份**
    # （`app/infra/ipregion/data/`，只带了 v4），部署方什么都不用做。
    #
    # 只有换库时才配：地址库半年就该更新一次，指到新文件即可，不用等发一次版。自带的那份因此
    # 一直不动，仓库里不会攒下第二个 10MB。v6 的库 35MB，没进仓库，不配的话 IPv6 来源的地址
    # 是"未知"（内网和非法 IP 照样判得出来）。
    #
    # 配了但文件不是个能用的 xdb，应用在启动时就报错 —— 不然归属地会静悄悄地全变成"未知"。
    ip_region_v4_xdb_path: str = ""
    ip_region_v6_xdb_path: str = ""

    # 接口限流总开关。关掉后挂了 rate_limit 依赖的接口不再计数，直接放行。压测和本地开发
    # 可以关，生产环境关掉等于登录、发邮箱/短信验证码、取图形验证码这四条接口失去次数限制。
    rate_limit_enabled: bool = True

    # 接口传输加解密。只有标了 @api_encrypt 的接口参与，标了就必须配好密钥，否则启动失败。
    # 这个头名是和前端约定的契约，两边要一起改。
    api_crypto_header: str = "X-Encrypt-Key"
    # 解请求用的 RSA 私钥（PEM，换行写成 \n），客户端持有配对的公钥
    api_crypto_private_key: str = ""
    # 加密响应用的 RSA 公钥（PEM），客户端持有配对的私钥。只有 @api_encrypt(response=True)
    # 才需要。注意这两个不是一对，是两对密钥各取一半。
    api_crypto_public_key: str = ""

    # 密码哈希的 bcrypt 轮数，每加 1 耗时翻倍。12 轮在现在的服务器上约 200-300ms，是安全和
    # 登录体验的常规折中，随硬件逐年上调。调大不影响存量哈希：轮数记在哈希串里，老密码照常
    # 校验得了，只有重新设置密码时才会用新轮数。
    password_bcrypt_rounds: int = Field(default=12, ge=4, le=31)

    # 自助注册开关的兜底值。真正生效的是参数表里的 sys.account.registerUser（按租户配、改完
    # 立刻生效），这一条只在那张表里没有这个键名时才用得上：接管一个已有的库，或者
    # alembic stamp head 跳过了初始数据。默认关闭，开着等于允许任何人往租户里加账号。
    # 关着时 POST /auth/register 一律拒绝，不查库也不校验验证码。
    register_enabled: bool = False

    # 这个部署是不是多租户。默认打开：开着时 GET /auth/tenant/list 回真实的租户列表，前端
    # 显示租户下拉框，登录要先选一家。单租户部署把它关掉——所有数据都落在默认租户下，补条件
    # 也是恒真，白白给每条语句多一个 tenant_id = '000000'。
    #
    # 它同时控制另外三件事：数据隔离（开着时 app/infra/db/scoping.py 会给每条 ORM 查询自动
    # 补 tenant_id 条件）、/system/tenant 那一整套租户管理接口挂不挂、以及动态租户切换生
    # 不生效。
    #
    # 装过数据之后两个方向都不要再改：改成 false，按租户隔离的接口会把所有租户的数据一起
    # 返回；改成 true，存量数据全在 000000 下，只有登 000000 的人看得见，别的租户是空的。
    # 两种都不会有任何地方报错。
    #
    # 自动补条件够不着三种写法，它们在打开之后仍然要自己带 tenant_id，不要因为"反正自动补"
    # 去删：没有租户上下文的路径（认证要先按租户查到人才知道租户是谁、后台任务）、显式跨租户
    # 的查询（租户同步要读默认租户当模板，那时上下文已经是目标租户）、以及 text() 原生 SQL
    # 和 Core insert()。删掉的后果是跨租户读写，同样不报错。
    tenant_enabled: bool = True

    # 图形验证码。关掉后 GET /auth/code 只回一个 captcha_enabled=false，不出图也不写 redis，
    # 前端据此不显示验证码输入框。关掉等于登录接口失去了唯一的机器人防线，只在内网部署
    # 或本地开发时关。
    captcha_enabled: bool = True
    # char：图上画什么答案就是什么；math：图上是算式（3+5=?），答案是算出来的结果。
    captcha_type: Literal["char", "math"] = "char"
    # 字符验证码的位数。4 位是可用性和强度的常规折中，再长用户会开始抱怨。
    captcha_char_length: int = 4
    # 算术验证码每个操作数的位数：1 → 个位数相加，2 → 两位数。给人心算，不要调大。
    captcha_number_length: int = 1
    # 验证码有效期（分钟）。对齐 RuoYi 的 CAPTCHA_EXPIRATION=2：够填完表单，又短到让
    # 打码平台来不及批量转卖。
    captcha_expire_minutes: int = 2

    # 邮箱验证码的有效期（分钟）。比图形验证码的 2 分钟长：这个码要先经过一次 SMTP 投递，
    # 收件箱延迟几十秒是常态，2 分钟会让一部分人拿到时已经过期。
    email_code_expire_minutes: int = 5
    # 同一个邮箱两次发码的最小间隔（秒）。这是发码接口目前唯一的防滥用手段——它不带任何
    # 身份凭据，谁都能调，调小等于把自己的 SMTP 账号交出去。
    email_code_resend_seconds: int = 60

    # 手机验证码的有效期（分钟）。和邮箱验证码一档：短信投递通常几秒，但运营商拥堵时
    # 延迟到几十秒是常态。
    sms_code_expire_minutes: int = 5
    # 同一个手机号两次发码的最小间隔（秒）。发码接口不带任何身份凭据，谁都能调，而短信
    # 是按条计费的，调小等于让别人花你的钱。
    sms_code_resend_seconds: int = 60
    # 登录验证码用哪个服务商模板，形如阿里云的 SMS_123456。SMS_PROVIDER=log 时用不上；
    # 换成真实服务商而这里还空着，那个 transport 应该在启动时就报错。
    sms_login_template_id: str = ""

    # 连续几次凭据错误就锁账号。对齐 RuoYi 的 user.password.maxRetryCount。
    # 计数按"租户 + 这次登录填的那个身份"算，不按 IP：换 IP 是最容易的事，按 IP 数等于没数。
    # 代价是知道别人账号名的人可以把它锁掉，所以不要配得太小。
    auth_max_retry_count: int = Field(default=5, ge=1)
    # 锁多久（分钟），同时也是错误次数的有效期：这段时间内没再错，计数自己过期归零。
    # 对齐 RuoYi 的 user.password.lockTime。
    auth_lock_minutes: int = Field(default=10, ge=1)

    # 访问令牌的有效期（分钟）。到期后前端拿 9999 自动续签，用户无感，调短的代价很小。
    # 它同时是"账号被停用后最长还能用多久"的上限：续签时才会重新查库校验用户和租户。
    #
    # **这是兜底值。** 实际用的是签发这条会话的那个端配的 `sys_client.active_timeout`，
    # 那一列 NOT NULL 带默认值（1800 秒，和这里的默认值相等），每一行都有值，所以正常路径
    # 上走不到这里——要改访问令牌的有效期，改的是客户端那一行，不是这个变量。真正用到兜底
    # 的只有加那几个字段之前签发的老会话。
    auth_access_token_expire_minutes: int = 30
    # 刷新令牌的有效期（天），也就是多久不打开系统就要重新输密码。
    # 每次续签都会换发一张新的并作废旧的，所以活跃用户不会被这个时间踢下线。
    #
    # **这是兜底值**，理由同 AUTH_ACCESS_TOKEN_EXPIRE_MINUTES：实际用的是
    # `sys_client.timeout`（默认 7 天，和这里相等）。
    auth_refresh_token_expire_days: int = 7
    # 一个账号最多同时在几台设备上登录，超了就把最早登录的那几台挤下线。0 表示不限。
    # 默认不限：一个后端骨架不该在使用者没提要求的时候替他决定"你的用户只能登两台"。
    # 配成 1 就是"顶号"——新登录把上一台踢掉。
    auth_max_devices: int = Field(default=0, ge=0)
    # 同端互斥：开了之后，同一种设备类型（sys_client.device_type，如 pc / android）上新登录
    # 会把这个账号在同类型端上的旧登录踢掉，手机和电脑仍可并存。
    # 默认关：多数后台系统允许一个人开两个浏览器窗口，开着它会让第二个窗口把第一个顶掉。
    auth_exclusive_device_type: bool = False
    # 在线设备列表要不要显示"最近活跃时间"。
    # 开了之后通过鉴权的请求会往 redis 写一次，这是整套会话机制里唯一按请求量计费的地方
    # （踢人和列表都只在写和查的时候花钱）。写入次数由下面那个窗口压过一道，压不掉的话
    # 不看这一列就整个关掉。
    auth_track_last_seen: bool = True
    # 同一台设备多少秒内不重复写活跃时间。0 表示每个请求都写。
    # 默认 10 秒：在线列表上"最近活跃"这一列精确到十秒完全够看，而写入次数从"每请求一次"
    # 降成"每台设备每十秒一次"，不再随请求量涨。
    # 判定在进程内存里做（`modules/auth/last_seen.py`），所以每个进程各写一次，实际写入率
    # 上界是"进程数 / 窗口"。
    auth_last_seen_throttle_seconds: int = Field(default=10, ge=0)
    # 闲置多少分钟算下线。0 表示不判，会话一直有效到刷新令牌过期为止。
    # 开了之后，超过这个时长没发过请求的会话在下一次用到（校验令牌、续签、列在线设备）时
    # 当场作废，用户要重新登录。对应 sa-token 的 activeTimeout。
    # 配它必须同时开 AUTH_TRACK_LAST_SEEN：活跃时间是判定的唯一依据，不记就没得判。
    #
    # 它**只有全局一份，不按端配**。`sys_client.active_timeout` 虽然名字来自 activeTimeout，
    # 配的却是访问令牌的有效期（双令牌模型下的对应物），和这一条是两回事。
    auth_idle_timeout_minutes: int = Field(default=0, ge=0)

    # 邮件发送。默认关闭，关着时调用发信会抛错而不是静默丢弃，免得上线后以为发出去了。
    mail_enabled: bool = False
    mail_host: str = ""
    mail_port: int = 465
    # SMTP 登录账号，留空表示服务器不需要认证（内网 relay）
    mail_user: str = ""
    # 多数邮箱服务商这里要填授权码而不是登录密码
    mail_password: str = ""
    # 默认发件地址，留空回落到 mail_user。可以写成 `客服 <no-reply@example.com>`
    mail_from: str = ""
    # 465 端口用 mail_ssl，587 端口用 mail_starttls，两个不能同时开。
    # 都关表示明文连接，此时只要服务器支持就仍会自动升级到 STARTTLS。
    mail_ssl: bool = True
    mail_starttls: bool = False
    # 单次发信的整体超时（秒）。发信在请求线程里同步等待，超时过长会把连接池占死。
    mail_timeout: float = 10.0
    # 一封信里所有附件加起来的上限，按原始字节算。默认 10MiB 是对着服务商 25MB 上限留的
    # 余量：附件在信里是 base64，编完要涨三分之一。超了当场拒，不等服务器退信 —— 那要先把
    # 整封信传上去才知道，而这期间附件的两份副本都在内存里。
    mail_attachment_max_size: ByteSizeSetting = Field(default="10MiB", validate_default=True, gt=0)

    # 短信发送。默认开着，因为默认通道不需要任何服务商账号。
    sms_enabled: bool = True
    # 用哪条通道发。log：不真发，把手机号、模板和变量写进 warning 日志，手机验证码登录
    # 从发码到发令牌照样跑得通。
    # **生产环境必须换成真实服务商**：验证码是明文进日志的，谁能读日志谁就能登录任何账号。
    # 接服务商的做法见 app/infra/sms/__init__.py。
    sms_provider: Literal["log", "tencent"] = "log"
    # 短信签名，国内每条短信必须带一个已报备的签名，如"某某科技"。log 通道用不上。
    sms_sign_name: str = ""
    # 服务商凭据。字段名沿用 sms4j / RuoYi 的 access-key-id / access-key-secret，
    # 腾讯云控制台把它们叫 SecretId / SecretKey。log 通道用不上，所以默认空。
    # 换成真实服务商而这几项还空着，应用会在启动时就报错，不会等到第一条验证码。
    sms_access_key_id: str = ""
    sms_access_key_secret: str = ""
    # 腾讯云的应用 ID，形如 1400006666，对应 sms4j 的 sdk-app-id。别家留空。
    sms_sdk_app_id: str = ""
    # 腾讯云的地域。短信不分地域，填哪个都能发，留空用 ap-guangzhou。
    sms_region: str = ""
    # 单个手机号一天最多发几条，0 表示不限。对齐 RuoYi 那份 yml 里的 account-max=30。
    # 它比 SMS_CODE_RESEND_SECONDS 那道冷却管得宽：冷却只拦验证码接口，这个拦所有发短信的
    # 调用方。挡的是同一个号被反复刷（卡着 61 秒能刷出一千多条），挡不住换号轮着发。
    sms_daily_max_per_phone: int = Field(default=30, ge=0)

    # 导入用户时给新账号设的初始密码的兜底值。真正生效的是参数表里的 sys.user.initPassword
    # （按租户配、改完立刻生效），这一条只在那张表里没有这个键名时才用得上。
    # **生产环境必须改掉**：这一批账号共用同一个密码，拿到导入表就等于拿到全部账号。
    # 改完还应该通知本人立即修改 —— 项目暂时没有"首次登录强制改密"，见 user 模块 README。
    # 两处都留空表示不设密码，导进来的账号登不进去，要管理员一个个重置。
    user_import_default_password: str = "123456"

    # 单次导出的行数上限。超了当场报错而不是静默截断 —— 少了几行的报表比报错难发现得多。
    # 10 万行的 xlsx 用 Excel 打开已经很勉强，真要更多应该走 CSV 导出。
    excel_export_max_rows: int = Field(default=100_000, ge=1)
    # 单次导入的行数上限。导入要逐行落库，行数直接决定这个请求占着连接多久。
    excel_import_max_rows: int = Field(default=10_000, ge=1)
    # 上传文件的大小上限。在解析之前拦：文件多大都得先整个收下来，等读到行数上限时
    # 带宽和磁盘已经花掉了。
    excel_import_max_size: ByteSizeSetting = Field(default="10MiB", validate_default=True, gt=0)
    # 导出临时文件放哪，留空用系统临时目录。容器里的 /tmp 常常是很小的 tmpfs，
    # 大导出要能挪到挂载卷上。
    excel_tmp_dir: str = ""

    # 上传到对象存储的单个文件大小上限。
    #
    # 走的是服务器中转，所以这个值同时决定了一次上传占着一个 worker 多久：100MB 的文件在
    # 10Mbps 的上行下要占八十秒。真要传大文件应该改成前端直传，见 modules/oss/README.md。
    #
    # 反向代理那一层也有自己的上限（nginx 的 client_max_body_size 默认只有 1MB），两处对不上
    # 时先撞上的是代理，报的是 413 而且不带业务信封。
    oss_max_upload_size: ByteSizeSetting = Field(default="50MiB", validate_default=True, gt=0)

    # 前端直传的单个文件大小上限。
    #
    # 直传的字节不经过本进程，所以这个值**不受** MAX_REQUEST_BODY_SIZE 约束，也不该被它罩住
    # —— 那条校验管的是"进到这个进程的请求体"，直传的请求体只有一个 token。
    #
    # 由桶按 POST Policy 的 content-length-range 强制，超限的请求在桶那边就被拒。上限 5GiB 是
    # S3 单次 POST 的协议上限，再大要接分片上传，本版没做。
    oss_direct_upload_max_size: ByteSizeSetting = Field(
        default="2GiB", validate_default=True, gt=0, le=5 * 1024**3
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @model_validator(mode="after")
    def _idle_timeout_needs_last_seen(self) -> Settings:
        """闲置超时靠活跃时间判定，不记活跃时间就没得判。

        启动时报错而不是悄悄不生效：那样部署方以为闲置会话会被清掉，实际上一条都不会掉线，
        而且这件事不看在线列表根本发现不了。
        """
        if self.auth_idle_timeout_minutes > 0 and not self.auth_track_last_seen:
            raise ValueError("AUTH_IDLE_TIMEOUT_MINUTES 要求同时开启 AUTH_TRACK_LAST_SEEN")
        return self

    @model_validator(mode="after")
    def _throttle_window_stays_under_idle_timeout(self) -> Settings:
        """节流窗口内的请求不判闲置，窗口够不到阈值以下的话就再也踢不掉闲置会话了。

        窗口 >= 阈值时，每隔不到一个窗口来一次的会话每次都落在窗口里，判定一次都不会执行。
        闲置超时于是静默失效，而在线列表看上去一切正常。
        """
        if self.auth_idle_timeout_minutes > 0 and (
            self.auth_last_seen_throttle_seconds >= self.auth_idle_timeout_minutes * 60
        ):
            raise ValueError(
                "AUTH_LAST_SEEN_THROTTLE_SECONDS 必须小于 AUTH_IDLE_TIMEOUT_MINUTES 换算的秒数"
            )
        return self

    @model_validator(mode="after")
    def _body_limit_covers_every_upload(self) -> Settings:
        """全局上限必须罩得住每个上传接口自己的上限。

        罩不住的症状很难查：OSS 配的 50MB 看上去好好的，传 20MB 却回 413，而错误来自一个
        跟 OSS 毫无关系的中间件。启动时就报出来，别等线上传文件的人来问。
        """
        limit = self.max_request_body_size
        for name, value in (
            ("OSS_MAX_UPLOAD_SIZE", self.oss_max_upload_size),
            ("EXCEL_IMPORT_MAX_SIZE", self.excel_import_max_size),
        ):
            if value > limit:
                raise ValueError(
                    f"MAX_REQUEST_BODY_SIZE({limit.human_readable()}) "
                    f"必须不小于 {name}({value.human_readable()})"
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
