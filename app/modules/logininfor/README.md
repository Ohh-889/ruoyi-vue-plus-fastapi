# logininfor

登录日志上下文。对应 RuoYi 的 `sys_logininfor`、`SysLoginService.recordLogininfor()`、
`SysLogininforServiceImpl` 和 `SysLogininforController`。

记的是**认证事件**：谁在什么时候、从哪个 IP、用什么设备，登录成功还是失败、登出、注册。
和操作日志（`sys_oper_log`）分开：那张表记的是"登录之后干了什么"，而且它的"操作人"来自
已解析的令牌——登录的时候还没有令牌，那一列只会是空的。所以认证接口一个都不标 `@oper_log`。

## 对外入口

`service.py` 的 `LoginInfoService`，外部模块只调它，不要 import `models.py` / `repository.py`：

- `record(attempt)` —— 记一条，自成一个事务。入参是 `LoginAttempt`（同样在 `service.py`）。
  调用方只有 `app/modules/auth/`。
- `list_logins(criteria, page)` / `iter_export_pages(criteria)` / `delete(info_ids)` / `clean()`
  —— 导出只收筛选条件，翻页是它自己的事
  —— 后台管理用，接口层调。

`api/v1/routes.py` 挂着四条接口，路径沿用 RuoYi：

| 接口 | 说明 |
| --- | --- |
| `GET /monitor/logininfor/list` | 分页查，条件和 RuoYi `selectPageLogininforList` 一致 |
| `POST /monitor/logininfor/export` | 按同一套条件导出 xlsx |
| `DELETE /monitor/logininfor/{infoIds}` | 批量删，逗号分隔 |
| `DELETE /monitor/logininfor/clean` | 清空当前租户的记录 |

**没有新增和修改**：这张表由认证流程写，能手工补一条或者改一条的审计记录不叫审计记录。

四条各卡一个权限码（`LoginInfoPerm`），取值逐字对齐 RuoYi 的
`@SaCheckPermission("monitor:logininfor:*")`；清空和批量删共用 `remove`，也跟着它。
`LoginInfoPerm.UNLOCK` 卡的那条接口不在本模块：解锁删的是登录失败计数，计数器归 auth，
接口跟着落在 `DELETE /auth/lockout/{identity}`。

## 导出

`POST /export` 是本模块唯一不走 `R` 信封的接口，回的是 xlsx 文件流。

筛选和排序和 `/list` 是同一套（`LoginInfoFilterQuery`，`LoginInfoListQuery` 就是它加分页），
但导出**不收分页参数**：导出的是条件命中的全部数据，声明 current/size 只会让 Swagger 上多出
两个填了不生效的参数。前端复用列表页的 query、照旧把它们带上，会被忽略而不是 422。
要"只导这几行"得传一批显式的 id，靠列表页翻到第几页定位不可靠。

`iter_export_pages()` 一页一页交出数据，写一页刷一页（`app/core/excel`），整张表不进内存。
翻页用 offset，所以导出期间新登录的记录会把后面的行往后推，页边界上可能重复一行 —— 换成按
id 游标能避免，但那样就不支持按任意列排序了，而导出要跟着列表页的排序走。

登录状态和设备类型导的是文案不是编号，翻译表在 `api/labels.py`，取自字典表：

| 列 | 字典类型 |
| --- | --- |
| `status` | `sys_common_status`（0 成功 1 失败） |
| `device_type` | `sys_device_type` |

状态用的**不是** `sys_normal_disable`（0 正常 1 停用）：两张字典的键一样、文案不一样，配错了
导出的每一行都在说另一件事。字典里没有的取值回落到原始值，一个还没配字典的部署照样导得出
东西。表头文案沿用 RuoYi `SysLogininforVo` 上的 `@ExcelProperty`，`tenantId` 没标，导出文件里
也没有租户号。

## 解锁接口在 auth，不在这里

RuoYi 把 `GET /monitor/logininfor/unlock/{userName}` 挂在同一个 Controller 上，本项目挪成了
`DELETE /auth/lockout/{identity}`：

- 它删的是登录失败计数，那个 key、它的格式和有效期都归 `modules/auth/lockout.py`。放这里的话
  logininfor 要反过来 import auth，而 auth 已经 import 了 logininfor（写日志那条路）。
- `identity` 是"登录时填的那个串"。三种登录方式各按自己的身份计数（账号名 / 邮箱 / 手机号），
  只认账号名的话另外两种锁上了没有解法。
- 改成 DELETE 是因为它会改状态，GET 不该。

## 为什么是同步写，不像 RuoYi 那样发异步事件

RuoYi 的监听器里要调一次 IP 归属地查询（`AddressUtils.getRealAddressByIP`，一个外部 HTTP
请求），所以它必须 `@Async` 才不拖慢登录。这里没有那一步，一次登录就是一条 INSERT，同步写
完更简单：不用管队列容量、不用管进程退出时队列里还压着的记录、失败也能当场知道。

操作日志那边有队列（`app/core/operlog`），因为它每个写接口都记，量级差一到两个数量级。
真要接 IP 归属地或者登录量涨上来，再把这一层挪到队列后面，`record()` 的签名不用变。

## 事务：单独提交

`record()` 自己 commit，不搭业务事务的车。登录失败那条记录必须留下来，而那次请求接着就要抛
异常 —— 跟着业务事务走的话会被一起回滚，一张查不到失败记录的登录日志表没有意义。

## 写失败了怎么办

这一层**照常抛**，由调用方决定。`AuthService._log_attempt` 把它吞掉并 `logger.exception`：
日志表写不进去时，让一个密码正确的用户登不进来是更坏的结果。这是本项目允许吞异常的那一类
（旁路逻辑不影响主流程），吞的地方写清了理由。

## 字段怎么来的

| 列 | 来源 |
| --- | --- |
| `user_name` | 失败时是用户填的那个串（账号名 / 邮箱），成功时是库里的账号名 |
| `status` / `msg` | 成功固定文案；失败记的就是发给用户的那一句，连"还可以再试 3 次"一起 |
| `ipaddr` | `Caller.ip`，走 `core/clientip.py`，`X-Forwarded-For` 只有开了 `TRUST_PROXY` 才认 |
| `login_location` | `app/infra/ipregion.py` 按 IP 算：非法 → `XX XX`，内网 → `内网IP`，公网查地址库 |
| `browser` / `os` | `useragent.py` 包了一层 `user-agents`，认不出留空 |
| `client_key` / `device_type` | `ClientService.ensure_grant_allowed()` 返回的那个端，客户端还没校验通过时留空 |
| `login_time` | 数据库的 `now()`，和审计字段、`sys_user.login_date` 用同一个时钟 |

所有字符串列**超长截断，不报错**：这些值来自请求头和用户输入，长度不受我们控制，为一个超长
的 UA 让登录失败是拿主流程给旁路字段陪葬。

## 已知缺口

- **公网 IP 的归属地是"未知"。** 内网和非法 IP 判得出来（`内网IP` / `XX XX`），公网地址要接
  一个地址库才有城市名，见 `app/infra/ipregion.py`。
- **登录、登出、注册三种事件只能靠 `msg` 分辨。** `status` 只有成功/失败两个值，跟着 RuoYi
  的表结构走。要按事件类型筛选得加一列。
- **没有自动清理策略。** 除了管理端手工点"清空"，这张表只增不减，登录频繁的部署要自己加定时
  清理或分区。
- **清空没有分布式锁。** RuoYi 在那条接口上挂了 `@Lock4j`，本项目还没有锁设施。并发点两次的
  后果是白删一遍，删不掉别人的东西，所以先不挡。
- **注册只记成功的那次。** 账号名被占、验证码错这类失败不进表：它记的是"谁进了系统"，
  一次没建成账号的尝试没有"谁"可记。RuoYi 记了，代价是表里混进一批指向不存在账号的行。
