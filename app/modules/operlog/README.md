# operlog

操作日志的落库端和后台查询。对应 RuoYi 的 `sys_oper_log` + `SysOperLogServiceImpl` +
`SysOperlogController`。

**采集不在这里**，在 `app/core/operlog/`（`@oper_log` 声明、`OperLogRoute` 拦截、队列和后台
消费协程）。core 只声明"日志最终要去哪"（`LogSink` 端口），这个模块回答"去 `sys_oper_log`
这张表"。

```
@oper_log 声明  →  OperLogRoute 采集  →  OperLogRecorder 队列  →  DbSink  →  sys_oper_log
        └────────────── app/core/operlog ──────────────┘          └── 这里 ──┘
```

## 对外入口

写入端是 `sink.py` 的 `DbSink`，由 `app/main.py` 的 lifespan 装进采集端：

```python
set_recorder(OperLogRecorder(DbSink(get_session_factory())))
```

它自己开会话，不复用请求级的那个：消费协程在后台跑，事件出队时那个请求早就结束了。写失败
不在这一层兜——`OperLogRecorder` 会 `logger.exception` 并丢掉这一批，日志挂了不能把消费协程
带走，否则后面所有日志都堵在队列里。

读取端是 `service.py` 的 `OperLogService`，`api/v1/routes.py` 挂着三条接口，路径沿用 RuoYi：

| 接口 | 说明 |
| --- | --- |
| `GET /monitor/operlog/list` | 分页查，条件和 RuoYi `buildQueryWrapper` 一致 |
| `POST /monitor/operlog/export` | 导出 xlsx，筛选和排序同上，不收分页参数 |
| `DELETE /monitor/operlog/{operIds}` | 批量删，逗号分隔 |
| `DELETE /monitor/operlog/clean` | 清空当前租户的日志 |

**没有新增和修改**：日志由 `@oper_log` 采集，能手工补一条或者改一条的审计记录不叫审计记录。
`ISysOperLogService.insertOperlog` 那条在这里是 `DbSink.write()`，不对外。

四条各卡一个权限码（`OperLogPerm`），取值逐字对齐 RuoYi 的
`@SaCheckPermission("monitor:operlog:*")`；清空和批量删共用 `remove`，也跟着它。

## 业务类型和状态对外是数字

查询和响应里的 `businessType` / `operatorType` / `status` 都是表里存的那个整数，不反查采集端
的 `BusinessType` 枚举。可筛的取值来自前端的 `sys_oper_type`、`sys_common_status` 字典，那张
字典里有本项目根本不产的码（8 生成代码），把入参反查成枚举会让一个合法的筛选变成 422，而正确
答案是"查不到"。

RuoYi 的 `businessType > 0` 才拼条件，所以在它那里选"其它"筛出来的是全部日志。这里 0 照常
当条件用。

**只有导出翻译成文案**，理由是导出文件是给人看的，一列 "1"、"3" 谁都读不懂。文案取自字典
（`api/labels.py` 调 dict 模块的用例入口），和列表页显示的是同一份；字典里没有这一项时回落到
原始数字，还没配字典的部署照样导得出东西。操作类别没有字典可查，RuoYi 那边也是写死在
`readConverterExp` 里的，所以那三个文案在 `api/labels.py` 自带一份。

## 清空为什么不是 TRUNCATE

`repository.delete_all()` 走 ORM 的 `delete()`，租户条件由 `infra/db/scoping.py` 自动补上，
只清当前租户那一份。`TRUNCATE` 会把所有租户的日志一起清掉，而且它隐式提交，包不进事务 ——
多租户部署上这是个只在生产复现的事故，`test_service.py` 里有一条专门盯它的用例。

清完表里立刻又有一条日志，那是这次清空自己的记录（RuoYi 也一样）。

## 为什么 sink 不放 infra/

按"碰不碰 IO"的分法它该在 `infra/`。但这张表的 ORM 模型在隔壁 `models.py`，sink 只是把事件
搬进去，跟着模型走；放 `infra/` 的话 `infra` 就要 import `modules`，依赖方向反了。

core 定义端口、外层实现，这本来就是依赖倒置该有的样子——sink 在哪一层不影响 core 一行代码。

## 三个枚举要翻译

采集端用字符串（`BusinessType.INSERT`、`OperStatus.FAIL`、`OperatorType.MANAGE`），表里三列
是整数，取值跟着 RuoYi 的枚举序号走——存量数据和现成的报表 SQL 都按数字筛。翻译表在 `constants.py`，漏一项会静默
落成 `0`（其它），报表上看不出错，所以 `test_sink.py` 拿两边的成员集合对比。

序号里有一个洞：8 是 RuoYi 的 `GENCODE`（生成代码），本项目没有代码生成器，不产这个码，
`CLEAN` 仍然排在 9。前端拿 `sys_oper_type` 字典翻译这一列，写成 8 的话清空操作在列表里会显示
成"生成代码"。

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

`oper_location` 由 `app/infra/ipregion/` 算：非法 IP → `XX XX`，内网 → `内网IP`，公网 →
查地址库（v4 的库跟着仓库走，查不到才是`未知`）。和 RuoYi 的
`AddressUtils.getRealAddressByIP()` 一样的三段判断。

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

- **导出里的请求参数、返回参数可能是半截 JSON。** 落库时就截到 4000 字符了，导出照原样写出来，
  不在导出这一层再截一刀。
- **清空没有分布式锁。** RuoYi 在那条接口上挂了 `@Lock4j`。并发点两次的后果是白删一遍，删不掉
  别人的东西，所以先不挡；等有了锁设施再补。
- **列表把 `operParam` / `jsonResult` 整列带出来。** 和 RuoYi 一样，前端的详情弹窗直接读这一
  行。两列各 4000 字符，一页 10 条最多 80KB。真嫌大就加一条只查详情的接口，别在列表里截断——
  截了排查问题时看到的是半截 JSON。
- **IPv6 地址的归属地是"未知"。** v4 的库跟着仓库走，IPv6 的那份 35MB 没进仓库，要认就自己
  下载并配上 `IP_REGION_V6_XDB_PATH`，见 `app/infra/ipregion/`。
- **只能手动清。** 清空是人点出来的，没有按时间自动淘汰，写接口多的部署要自己加定时清理或
  分区。
- **队列满会丢日志。** 这是刻意的：日志不能拖垮业务。真丢了会有 `logger.warning`，量大就把
  `OperLogRecorder` 的 `maxsize` / `batch_size` 调大，或者换成落消息队列的 sink。
- **进程被 kill -9 时队列里的会丢。** 正常关闭走 lifespan，`close_recorder()` 排在
  `close_engine()` 之前，会先把队列排空。
