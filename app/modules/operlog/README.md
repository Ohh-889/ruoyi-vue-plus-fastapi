# operlog

操作日志的落库端。对应 RuoYi 的 `sys_oper_log` + `SysOperLogServiceImpl`。

**采集不在这里**，在 `app/core/operlog/`（`@oper_log` 声明、`OperLogRoute` 拦截、队列和后台
消费协程）。core 只声明"日志最终要去哪"（`LogSink` 端口），这个模块回答"去 `sys_oper_log`
这张表"。

```
@oper_log 声明  →  OperLogRoute 采集  →  OperLogRecorder 队列  →  DbSink  →  sys_oper_log
        └────────────── app/core/operlog ──────────────┘          └── 这里 ──┘
```

## 对外入口

`sink.py` 的 `DbSink`，由 `app/main.py` 的 lifespan 装进采集端：

```python
set_recorder(OperLogRecorder(DbSink(get_session_factory())))
```

它自己开会话，不复用请求级的那个：消费协程在后台跑，事件出队时那个请求早就结束了。写失败
不在这一层兜——`OperLogRecorder` 会 `logger.exception` 并丢掉这一批，日志挂了不能把消费协程
带走，否则后面所有日志都堵在队列里。

## 为什么 sink 不放 infra/

按"碰不碰 IO"的分法它该在 `infra/`。但这张表的 ORM 模型在隔壁 `models.py`，sink 只是把事件
搬进去，跟着模型走；放 `infra/` 的话 `infra` 就要 import `modules`，依赖方向反了。

core 定义端口、外层实现，这本来就是依赖倒置该有的样子——sink 在哪一层不影响 core 一行代码。

## 三个枚举要翻译

采集端用字符串（`BusinessType.INSERT`、`OperStatus.FAIL`、`OperatorType.MANAGE`），表里三列
是整数，取值跟着 RuoYi 的枚举序号走——存量数据和现成的报表 SQL 都按数字筛。翻译表在 `constants.py`，漏一项会静默
落成 `0`（其它），报表上看不出错，所以 `test_sink.py` 拿两边的成员集合对比。

## 谁干的：只有需要登录的接口才有

`oper_name` / `dept_name` / `tenant_id` 来自 `request.state.user`，由认证模块的 `CurrentUserDep`
在解析令牌时挂上去。部门名是登录那一刻查好存进会话的，这里不查库。

**规律很简单：声明了"需要登录"的接口才记得出人。** 匿名接口（登录、发码）记不出，租户落到
默认的 `000000`——那是事实，不是漏采。

不从 `infra/db/tenant.py` 那个 ContextVar 取租户：core 不能 import infra，方向是反的。

## operator_type 由接口自己声明

```python
@oper_log("小程序下单", business_type=BusinessType.INSERT, operator_type=OperatorType.MOBILE)
```

默认 `MANAGE`（后台用户），和 RuoYi 的注解默认值一样。**不去猜**：想从 User-Agent 或者
客户端 id 反推的话，同一个接口被 App 和后台都调时会记出两种值，而这一列的用途恰恰是筛
"后台干的"。

## 归属地在落库这一步才解析

`oper_location` 由 `app/infra/ipregion.py` 算：非法 IP → `XX XX`，内网 → `内网IP`，公网 →
查地址库（没接就是`未知`）。和 RuoYi 的 `AddressUtils.getRealAddressByIP()` 一样的三段判断。

解析放在 sink 而不是采集端，有两个原因：core 不能 import infra；而且查库的开销落在后台
消费协程上，不占请求。

## 认证接口为什么不在这张表里

登录、登出、注册都**没标** `@oper_log`，它们进的是 `sys_logininfor`（见 `modules/logininfor`）：
那张表有客户端、浏览器、操作系统、失败原因，操作日志一样都没有；而登录时还没有身份，
"操作人"那一列永远是空的。两边都记等于同一件事写两张表，还得同时维护。RuoYi 也是这么分的，
它的 `AuthController` 上一个 `@Log` 都没有。

`POST /auth/email/code` 是例外，它标了——记的是"谁的邮箱在什么时候被请求发码"，登录日志不
覆盖这件事。

## 已知缺口

- **没有接口层。** 查不了、导不出、清不掉。RuoYi 有列表、导出、清空、按 id 删四个接口。
- **公网 IP 的归属地是"未知"。** 内网和非法 IP 判得出来（`内网IP` / `XX XX`），公网地址要接
  一个地址库才有城市名，见 `app/infra/ipregion.py`。
- **没有清理策略。** 这张表只增不减，写接口多的部署要自己加定时清理或分区。
- **队列满会丢日志。** 这是刻意的：日志不能拖垮业务。真丢了会有 `logger.warning`，量大就把
  `OperLogRecorder` 的 `maxsize` / `batch_size` 调大，或者换成落消息队列的 sink。
- **进程被 kill -9 时队列里的会丢。** 正常关闭走 lifespan，`close_recorder()` 排在
  `close_engine()` 之前，会先把队列排空。
