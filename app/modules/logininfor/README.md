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
- `list_logins(criteria, page)` / `delete(info_ids)` / `clean()` —— 后台管理用，接口层调。

`api/v1/routes.py` 挂着三条接口，路径沿用 RuoYi：

| 接口 | 说明 |
| --- | --- |
| `GET /monitor/logininfor/list` | 分页查，条件和 RuoYi `selectPageLogininforList` 一致 |
| `DELETE /monitor/logininfor/{infoIds}` | 批量删，逗号分隔 |
| `DELETE /monitor/logininfor/clean` | 清空当前租户的记录 |

**没有新增和修改**：这张表由认证流程写，能手工补一条或者改一条的审计记录不叫审计记录。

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

- **没有导出接口。** RuoYi 的 `POST /export` 回一个 Excel 文件流，本项目还没有 Excel 设施，也
  没有别的模块开了这个头。要做的话先在 `infra/` 里加导出能力，再在这里挂一条。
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
