# tenant

租户上下文。对应 RuoYi 的 `sys_tenant` 和 `sys_tenant_package`。

管着三件事：登录页那个租户下拉框挑哪几家（路由在 auth 模块的 `GET /auth/tenant/list`，规则在
这里）、`/system/tenant` 那一整套租户管理，以及 `/system/tenant/package` 那一整套套餐管理。

## 为什么套餐不是一个独立模块

两张表互相要对方：开通租户和同步套餐要问套餐"里面有哪些菜单"，删套餐要问租户表"还有没有人
在用"。拆成两个模块之后这两个方向都得穿过模块边界，装配层直接成环，得再造一个窄入口加一组
Protocol 才绕得开——为一张六列的表。

RuoYi 那边同样是两个 Controller 共用一个 `sys` 模块，`dict` 在这个项目里也是这么放的
（`SysDictTypeController` + `SysDictDataController` → 一个 `dict` 模块）。

真要拆的信号：套餐长出自己的规则（计费、配额、版本升降级），或者出现租户之外的第二个消费者。

## 目录

一个模型一个文件、一个 service 一个文件，每个包的 `__init__.py` 只做 re-export 和写清这一包
装的是什么。包外一律从包根 import，不要点到子模块。

```
models/       Tenant / TenantPackage        业务规则守在实体上
dto/          用例的出入参                   TenantView、TenantDraft、TenantPackageDraft…
listing/      列表筛选条件                   接口层、用例、仓储三边都要 import，所以独立成包
repository/   两张表各一个仓储
service/      四个用例入口，见下一节
api/v1/routes 两个前缀各一个路由文件，`__init__.py` 合并成一个 router
```

`dto/` **不是**升档成 `application/dto.py`：那一层的触发点是出现第二个调用入口，现在只有 HTTP
一条路。它单独成包只是因为四个 service 各占一个文件之后，这些类型被好几个共用。

## 对外入口

### 别的模块调的：`TenantService`

外部模块只调它，不要 import `models/` / `repository/`（用例的出入参在 `dto/`，那个可以拿）：

- `ensure_usable(tenant_id)` —— 租户存在、没停用、没过期。登录和续签令牌都要过这一道，
  放在校验账号密码之前：租户停掉之后，它名下的人该看到"租户已停用"，而不是一个账号一个
  账号地试出密码是对的、但进不去。
- `ensure_can_accept_new_user(tenant_id, current_user_count)` —— 在上面那三条之外再判人数
  上限。人数由调用方数好传进来，用户表属于 user 上下文，这一层不查它。
- `package_menu_selection(package_id)` —— 租户套餐里配了哪些菜单，外加 `menu_check_strictly`。
  菜单模块拿它回显套餐的菜单树。套餐不存在时抛 `TenantPackageNotFound`。
- `list_choices(host=, unrestricted=)` —— 登录页的租户下拉框，返回 `TenantChoices`。
  `host` 是请求打在哪个域名上，由调用方从请求里取好传进来；`unrestricted=True` 时不按域名筛。
  规则见下一节。
- `list_tenants` / `iter_export_pages` / `get` —— 租户管理页的查询。

现在的调用方是 `app/modules/auth/`（注册、登录、`GET /auth/tenant/list`，以及每个已登录请求
的动态租户）和 `app/modules/menu/`（套餐的菜单树）。

### 本模块路由调的：`TenantAdminService` / `TenantPackageService` / `DynamicTenantService`

写侧和动态租户分开成几个类，装配也分两处：`TenantService` 和 `DynamicTenantService` 在模块根
的 `dependencies.py`（别的模块要拿），`TenantAdminService` 和 `TenantPackageService` 在
`api/deps.py`（只有本模块用，前者还要拖上五个上下文）。

`TenantPackageService` 只碰 `sys_tenant_package` 一张表，外加一次"这个套餐还有没有租户在用"
的点查。它不认识开通租户那条链路。

## 接口

**整套路由只在 `TENANT_ENABLED` 打开时挂载**（`app/api/v1/router.py`），对应 RuoYi 的
`@ConditionalOnProperty(value = "tenant.enable", havingValue = "true")`。关着的时候这些路径
根本不存在，回 404。RuoYi 在 `syncTenantDict` / `syncTenantConfig` 里那句"当前未开启租户模式"
因此没有对应物。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/system/tenant/list` | 分页查询 |
| POST | `/system/tenant/export` | 导出 xlsx |
| GET | `/system/tenant/{id}` | 详情 |
| POST | `/system/tenant` | 新增并开通（`@api_encrypt`） |
| PUT | `/system/tenant` | 修改 |
| PUT | `/system/tenant/changeStatus` | 状态 |
| DELETE | `/system/tenant/{ids}` | 批量软删 |
| GET | `/system/tenant/dynamic/{tenantId}` | 切到别家租户 |
| GET | `/system/tenant/dynamic/clear` | 切回来 |
| GET | `/system/tenant/syncTenantPackage` | 按套餐重算角色菜单 |
| GET | `/system/tenant/syncTenantDict` | 补字典 |
| GET | `/system/tenant/syncTenantConfig` | 补参数配置 |
| GET | `/system/tenant/package/list` | 套餐分页查询 |
| GET | `/system/tenant/package/selectList` | 套餐下拉框（只给正常状态的） |
| POST | `/system/tenant/package/export` | 导出 xlsx |
| GET | `/system/tenant/package/{packageId}` | 详情 |
| POST | `/system/tenant/package` | 新增 |
| PUT | `/system/tenant/package` | 修改 |
| PUT | `/system/tenant/package/changeStatus` | 状态 |
| DELETE | `/system/tenant/package/{packageIds}` | 批量软删 |

三条同步是 GET 却会写数据，和 RuoYi 一致：前端已经这么调了，改成 POST 要两个仓库一起发版。

租户和套餐两组接口都是超管门禁加权限点两道一起挂，对齐 RuoYi 那边
`@SaCheckRole(SUPER_ADMIN)` + `@SaCheckPermission` 两个注解一起用的写法。权限码在
`constants.py` 的 `TenantPerm` / `TenantPackagePerm`。

**动态租户切换和两条同步（字典、参数）只有超管门禁，没有权限点**，RuoYi 在那三条上也没挂：
它们卡的是"你是不是平台方"这个身份，不是一个能配给某个角色的权限。

### 和 RuoYi 有意不同的几处

- **`tenantId` 不收**。新增时由服务端随机生成六位数字（`secrets`，不是 `random`：这一串会
  出现在登录请求里）；修改和状态那两条按主键定位。RuoYi 收下 `tenantId` 再用它判"是不是管理
  租户"，而那是客户端传来的值，不传就绕过了整道检查。这里按主键把行读出来再判。
- **管理租户按编号和主键各挡一次**。RuoYi 删除时只看主键 1，而主键是自增的，从别处导数据
  进来时那一行未必还是 1。
- **企业名称重复回 409、套餐不存在回 404**，不是 RuoYi 那种 200 包着 `R.fail`。
- **不收 `expireTime` 当筛选条件**。RuoYi 那条是等值匹配，而过期时间精确到秒，填了永远查不
  出东西。
- **套餐的 `menuIds` 收发都是数字数组**，RuoYi 提交时收数组、返回时给逗号串。逗号分隔是这张
  表的存储形状，漏到接口上的话菜单树、表单回填、导出每一处都要自己 split 一次，漏掉一处的
  表现是菜单树整棵不勾。导出文件里仍然是逗号串，一格塞不下数组。
- **套餐下拉框只回 `packageId` + `packageName`**，RuoYi 回完整 VO。下拉框用不上 `menuIds`，
  而那一列最长 3000 字符。
- **套餐名重复回 409、套餐被租户占用回 409、删不存在的套餐回 404**，不是 RuoYi 那种 200 包着
  `R.fail`。被占用时错误里带的是具体哪几个 id：一次删五个被拦下来，操作者得知道是哪一个。
- **`changeStatus` 只收主键和状态**。RuoYi 走整个 BO 再 `updateById`，靠 MyBatis-Plus 忽略
  null 才只改了状态一列，前端顺手多带一个 `packageName` 就会连名字一起改掉。
- **删套餐不收 `isValid` 开关**。RuoYi 的 `deleteWithValidByIds(ids, isValid)` 里那个参数在
  接口层永远是 true，暴露出去等于给前端一条绕过占用校验的路。

## 开通一家新租户

`POST /system/tenant` 不只是插一行。一家只有 `sys_tenant` 记录的租户是空壳：没有部门、没有
角色、没有账号、没有字典，建完谁都登不进去。所以一次请求要跨五个上下文，在**同一个事务**里
按这个顺序落地：

1. `sys_tenant` 一行，编号随机生成且避开所有用过的（含软删除的）
2. 根部门，名字就是企业名
3. 管理员角色（`role_key = admin`），授予套餐里那批菜单，数据范围绑到根部门
4. 管理员账号，挂上那个角色
5. 回过头把部门负责人设成这个账号
6. 从默认租户复制字典和参数配置

顺序不能动：部门要先有 id 才能绑角色的数据范围，角色要先有 id 才能挂到账号上，账号建完才
知道负责人是谁。中途任何一步失败整段回滚，不会留下一家建了一半、又占着企业名称的租户。

### 那五个上下文怎么调到的

`ports.py` 里是四个 Protocol，实现摆在各自模块根上的 `<模块>/provisioning.py`：

| 端口 | 实现 |
| --- | --- |
| `DeptProvisioning` | `app/modules/dept/provisioning.py` |
| `RoleProvisioning` | `app/modules/role/provisioning.py` |
| `UserProvisioning` | `app/modules/user/provisioning.py` |
| `TenantDataSeeding` | `app/modules/dict/provisioning.py`、`app/modules/config/provisioning.py` |

不直接调对方的 `XxxAdminService`，两条理由。一是事务：那几个 service 每次调用自己 commit 一
次，开通中途失败就回滚不掉了。二是环：它们的装配绕来绕去最后都会绕回 tenant（user 的写用例
要问租户"人数到上限没有"），tenant 再去 import 它们，测试里连对象都构造不出来。窄入口只碰
自己那一两张表，谁都能 import——和 `user/directory.py`、`user/occupancy.py` 是同一个做法。

### 跨租户的读和写

开通和同步是这个项目里唯二"一次请求动两家租户数据"的地方，两个方向各有各的写法：

- **写进目标租户**：调用方用 `tenant_scope(目标租户)` 切上下文，实现里一个 `tenant_id` 都不
  填，由 `infra/db/scoping.py` 自动补。自己填的话，填错时是一条静默写进别人家的数据；靠
  scoping 填，填错会当场撞出 `CrossTenantWrite`。
- **读源租户**：仓储里显式 `execution_options(skip_tenant_filter=True)` 加 `tenant_id ==`。
  同步时上下文已经切到目标租户了，自动补的条件正好是反的。

### 同步是"补齐"，不是"覆盖成和默认租户一样"

字典按 `dict_type` / (`dict_type`, `dict_value`) 判重，参数按 `config_key`。所以一家租户改过
某项的文案、或者把某个参数改成自己的值，同步不会覆盖回去——那正是租户级字典和参数存在的
理由。租户自己删掉的那一项也不会被补回来。只有源租户后来新增的才会进来。

`syncTenantPackage` 那条不对称：管理员角色整体换成套餐里的菜单，其余角色只做减法。套餐缩水时
所有人跟着收窄，套餐扩容时别的角色不自动放开——那是管理员分配过的范围。

## 动态租户

超管调 `GET /system/tenant/dynamic/{tenantId}` 之后，他后续的每个请求都按切过去的那家租户
算数据。落地在两处：`dynamic.py` 存 redis，`auth/dependencies.py` 的 `_enter_data_scope` 在解析
令牌时读它，用它覆盖会话里的租户。操作人不跟着变，审计列记的仍然是超管本人。

**key 必须在 `global:` 命名空间下。** redis 客户端开了 `tenant_aware` 之后普通 key 会带上当前
租户段，而这个 key 恰恰是在"当前租户是谁"定下来之前读的：写它时上下文是超管自己的租户，清它
时已经是切过去的那家，跟着租户走就会清不掉，人再也回不到自己的租户。

租户列表那条接口不受它影响：`sys_tenant` 不带隔离列，切过去之后看到的仍然是全部租户，否则
超管切进去就再也切不回来。

**redis 这边只有一半自动跟着切。** 不带 `global:` 前缀的 key 由客户端在发命令那一刻从上下文
取租户段（参数缓存、字典缓存、OSS 配置缓存），跟数据库那边一致，不用管。`global:` 下的 key
客户端不加租户段，租户是拼在 key 里的一个参数，跟不跟着切完全取决于调用方传了什么——会话索引
和登录失败计数就是这一类，接口层得声明 `EffectiveTenantDep` 取租户，拿 `session.tenant_id` 的
症状是同一个页面上两块数据分属两家租户。新加这类 key 时按同一条判断。

单租户部署下这条功能整个是空操作，`effective_tenant_id` 直接返回会话里的租户，一次 redis
都不查——它在每个已登录请求的路径上。

## 下拉框挑哪几家

`TENANT_ENABLED=false`（默认）时一次库都不查，只回 `enabled=False`，前端不显示下拉框。
这个开关同时控制数据隔离：开着时 `app/infra/db/scoping.py` 才会给查询自动补 `tenant_id`
条件，redis key 才带租户段。单租户部署里所有数据都在默认租户下，补了也是恒真。

开着时按这个顺序：

1. 超管（`unrestricted=True`）看到全部。他要在别家的域名下也进得去，否则管不了那家租户。
2. 否则按域名筛，`sys_tenant.domain` 和请求域名不区分大小写地比。
3. 一条都匹配不上时回全量。多数部署根本不给租户配域名，按空列表返回的话下拉框是空的，
   谁都登不进去。

停用和过期的租户也在列表里。选中它们的人会在登录时拿到"租户已停用/已过期"，比下拉框里凭空
少一家、让人以为是自己记错了公司名要好排查。

给出去的只有 `tenant_id` / `company_name` / `domain` 三个字段：这个接口不要凭据，多一个字段
就是多一条能被匿名抓走的企业信息。

## 这两张表不带 tenant_id 隔离

`Tenant` / `TenantPackage` 继承的是 `AuditedBase`，不是 `TenantBase`——对应 RuoYi 里它们
`extends BaseEntity` 而不是 `TenantEntity`。

`sys_tenant` 上确实有一列叫 `tenant_id`，但那是**这个租户自己的编号**，别的表用它标记数据属于
谁。租户表自己没有上级租户。

`app.infra.db.tenant.DEFAULT_TENANT_ID`（`"000000"`）留在 infra 那边不动，`TenantScoped` 的
默认值要用它，反过来 infra 不能 import 业务模块。

## 租户编号唯一，连软删除的也算

```python
UniqueConstraint("tenant_id", name="uq_sys_tenant_tenant_id")
```

这里和 `sys_user` 的做法**故意相反**：`sys_user` 软删除时会把账号名改成 `原名#<id>` 把名字腾
出来，租户编号则一辈子不许复用。

原因是删掉一个租户之后，它名下的用户、部门、业务数据仍然躺在库里带着那个编号。新租户复用同
一个编号，第一次查询就会读到上一个租户的全部数据。撞唯一索引正是想要的结果。生成新编号时
`all_tenant_ids()` 因此不过滤 `del_flag`。

## 业务规则在哪

`models/tenant.py` 上三条：

- `Tenant.ensure_usable()` —— 停用抛 `TenantDisabled`，过期抛 `TenantExpired`。两者分开是因为
  前端要引导到不同的地方，一个找管理员、一个去续费。
- `Tenant.is_expired(now)` —— `expire_time` 为空表示永不过期。
- `Tenant.ensure_can_add_account(current_count)` —— `account_count` 为 `-1` 表示不限。直接拿它
  比大小的话，任何租户加第一个用户就会被挡下。

`menu_ids` 那一列的编解码在 `models/tenant_package.py` 上，两个方向待在一起：`menu_id_list`
解析成 id 列表，`assign_menu_ids()` 写回去。别处不要自己拼逗号。

管理租户不许改、不许停、不许删这一条在 `service/tenant_admin_service.py` 的
`_ensure_not_management()`。

## 已知缺口

- **改套餐不会重算已经挂在它上面的租户。** 和 RuoYi 一致：菜单改完要管理员再点一次
  `syncTenantPackage`，忘了点的话套餐显示的和租户实际拿到的对不上。自动重算的代价是改一个
  套餐可能悄悄改掉几百家租户的权限，而操作日志上只有一条"修改套餐"。
- **套餐名称唯一只有一道软检查**，没有唯一索引，两个请求同时用同一个名字会一起通过。同企业
  名称那条。
- **`menu_ids` 的长度卡在请求体上**（按拼接后的串算，不能超过 3000 字符），不是数据库约束。
  绕开接口直接写库仍然会被 MySQL 静默截断。
- **动态租户没有过期时间**，和 RuoYi 一致。忘了调 `dynamic/clear` 的话这个视角一直挂着，下次
  登录进来看到的还是别人家的数据。切过去之后目标租户被删掉也不回退，那时所有查询都是空的
  ——每个请求回查一次库能挡住，代价是给所有请求加一次点查。
- **企业名称唯一只有一道软检查**，没有唯一索引。两个请求同时用同一个名字建租户会一起通过，
  结果是列表里出现两家同名企业。RuoYi 也只有这一道。
- **人数上限在并发下会超一两个**：两个请求拿到同一个当前人数一起通过。要严格卡住得锁租户行，
  代价是每次建用户都串行化。
- **`expire_time` 是不带时区的 `DATETIME`**，和审计字段一样取数据库服务端时区。`is_expired()`
  的 `now` 必须和写库时同一个时区，跨时区部署会差出几个小时且不报错。
- **同步的缓存清在提交之前**。这一步失败不该把整个同步回滚掉，代价是万一事务最后回滚了，
  缓存白清一次；并发下还可能有读请求在提交前把旧值重新缓存回去。
- **同步不分批**：一次把源租户的全部字典和参数读进内存，再按租户逐家比对。租户数上千时这一
  次请求会很重，而它是人手点的低频接口。
- **`package_id` 指向 `sys_tenant_package`，没有外键**；`sys_user.tenant_id` 指向
  `sys_tenant.tenant_id`，也没有外键。跨模块的约束会把两个模块的 schema 焊死，将来拆服务时得
  先拆约束，RuoYi 全项目也没建过外键。完整性由用例保证。
- **`menu_ids` 存成逗号分隔的字符串**，规范做法是关联表。保持这个形状是为了和 RuoYi 的存量数据
  以及前端提交的格式对得上。真要改的话，前端和导入脚本都要跟着动。
- **没迁 RuoYi 的工作流同步**（`insertByBo` 末尾那段 `workflowService.syncDef`）：这个项目还
  没有工作流模块。
- `55c723a4ee4b_seed_initial_tenant.py` 初始化 `000000` 管理组租户，使 `TenantBase` 的默认
  租户编号与部门、用户 seed 数据对应。
