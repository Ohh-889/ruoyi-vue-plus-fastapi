# user

用户上下文。对应 RuoYi 的 `sys_user`，但只承担"用户是谁"，角色、部门、菜单各自是别的上下文。

当前有表结构、用例，RuoYi `SysUserController` 和 `SysProfileController` 的全部接口。

## 对外入口

HTTP。路径沿用 RuoYi 的驼峰写法，前端不用改；除 `getInfo` 和个人中心那四条外，每条卡一个
权限码（`UserPerm`），取值逐字对齐 RuoYi 的 `@SaCheckPermission("system:user:*")`。那几条不卡是
因为每个登录用户都要打，挡了谁都进不去。`/importTemplate` 跟着 `import` 走，RuoYi 那条一个注解
都没挂——模板只有要导入的人用得上。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/system/user/list` | 分页列表 |
| GET | `/system/user/getInfo` | 当前登录者 + 他的权限标识和角色标识 |
| GET | `/system/user/optionselect` | 用户下拉框，只回没停用的 |
| GET | `/system/user/list/dept/{deptId}` | 一个部门下的用户，不含下级 |
| GET | `/system/user/authRole/{userId}` | 授权界面：这个人 + 全部角色（挂着的 `flag` 为 true） |
| PUT | `/system/user/authRole` | 把这个人的角色整体换成勾中的这批 |
| PUT | `/system/user/resetPwd` | 重置密码 |
| PUT | `/system/user/changeStatus` | 停用 / 启用 |
| POST | `/system/user` | 新增 |
| PUT | `/system/user` | 修改 |
| DELETE | `/system/user/{userIds}` | 批量删除 |
| POST | `/system/user/export` | 按列表筛选条件导出 xlsx |
| POST | `/system/user/importData` | 导入 xlsx / xls |
| POST | `/system/user/importTemplate` | 下载导入模板 |
| GET | `/system/user/` | 新增表单的角色候选（不带 id 的那条） |
| GET | `/system/user/{userId}` | 详情 + 角色和岗位候选 |
| GET | `/system/user/profile` | 个人中心：本人 + 角色名和岗位名拼的两个串 |
| PUT | `/system/user/profile` | 改自己的昵称、邮箱、手机号、性别 |
| PUT | `/system/user/profile/updatePwd` | 改自己的密码，要验旧密码 |
| POST | `/system/user/profile/avatar` | 换自己的头像，表单字段名 `avatarfile` |

路由分两个文件（`api/v1/routes/user_routes.py` 和 `profile_routes.py`），对应 RuoYi 那两个
Controller。**个人中心那一份必须先 include**，否则 `/system/user/profile` 会被
`/system/user/{userId}` 抢先匹配，然后按"用户 id 不是整数"回 422。

列表支持账号、昵称、状态、手机号、创建时间、部门子树、用户 id 筛选，以及
`orderByColumn/isAsc` 白名单排序。兼容 RuoYi 的 `pageNum/pageSize` 和
`params[beginTime]` / `params[endTime]`，同时保留本项目前端使用的 `current/size`。

### 手机号和邮箱按权限脱敏

`UserResponse` 上这两个字段标了 `Sensitive`，没有 `system:user:edit` 的人拿到的是
`138****0000` / `b***@example.com`。规则和现成策略见根 `README.md` 的"响应字段脱敏"。

三处要一起看：

- **个人中心那几条挂了 `allow_self_view()`**，本人看自己的资料是完整的。RuoYi 为这件事单开了
  一份不带注解的 `ProfileUserVo`，本项目只有 `UserResponse` 一份契约。
- **导出的 xlsx 也脱敏**。导出取值不经过 Pydantic 序列化，由 `core/excel/writer.py` 显式补了
  一次；`UserExportRow` 上的注解和响应体那份是同一套。
- **role 模块的授权穿梭框回的是同一批人**（`AuthUserResponse`），那边也标了。只在这边标等于
  留了个从角色授权页绕过去看明文的口子。

### 和 RuoYi 不一样的几处

- **新增和修改回的是那个用户，不是 `R<Void>`。** 和本项目 role / post / dept 三个模块一致，
  前端保存后不用再打一次详情。
- **删除、新增时不存在的关联 id 一律报错，不静默跳过。** 批量删是从列表页勾出来的，勾中的人
  已经不在库里说明这一页的数据过期了，静默成功会让操作者以为自己删掉了别的东西。
- **超管角色被勾中时直接拒**，RuoYi 是从列表里静默剔掉。勾了又提示成功的话，操作者没有任何
  办法知道那一项其实没生效。
- **修改用户不读请求体里的 `password`。** 字段还收着（RuoYi 前端原样回传整个 SysUserBo），但
  一个字节都不落库：接上它等于给"编辑用户"这个权限附赠了改任何人密码的能力，而重置密码是
  单独一条接口。
- **详情的 `postIds` / `posts` 在没挂部门时是空数组**，RuoYi 给 null。`roleIds` 那边本来就是
  数组，统一成数组前端少一层判空。
- **每条回用户的接口都带 `roleIds` / `postIds` / `roles` / `posts`**，包括列表和 `getInfo`。
  RuoYi 只在详情里给，前端要显示角色名就得再打一次详情。id 和对象两份都给：表格显示读对象，
  表单回填读 id。没挂任何角色或岗位的人是空数组，不会是 null。
- **`roleId` 这个字段没有**。RuoYi SysUserVo 里有它，但那边也没有任何查询会填，位置换成了
  `posts`，和 `roles` 对称。
- **个人中心的 `user` 用的是列表和详情里同一份 `UserResponse`**，没有照抄 ProfileUserVo。那份
  在 RuoYi 是为了绕开脱敏注解才单开的，本项目的手机号和邮箱不脱敏，再来一份只是多一处要跟着
  改的契约。`roleGroup` / `postGroup` 照旧给，个人中心页面直接显示它们。
- **改个人信息回的也是改完那一份**，RuoYi 是 `R<Void>`。改完昵称右上角要立刻显示新的，前端不用
  再打一次 `GET /profile`。
- **个人中心的邮箱和手机号收空串当没填。** 表单里清空是正常操作，清空后前端回传的是 `""`，
  不转成 null 会撞上格式校验，用户看到的是一条 422 而不是"已保存"。RuoYi 那边是 Jakarta 的
  `@Email` 对空串放行，行为对齐它。管理端新增 / 修改用户那两个请求体没有这条，它们的表单不会
  提交空串。

`service.py` 的 `UserService`（查询和登录相关），外部模块只调它，不要 import `models.py` /
`repository.py`：

- `register(tenant_id=, username=, password=)` —— 注册一个用户，返回落库后的 id。密码在这里
  哈希，明文不往下走。一次调用一个事务。管理端建号走的是下面的 `UserAdminService.create`。
- `count_in_tenant(tenant_id)` —— 租户下还活着的用户数。租户模块判人数上限要用它。
- `verify_credentials(tenant_id=, username=, password=)` —— 只比对密码，对得上返回用户 id，
  否则抛 `BadCredentials`。**不判账号状态**：调用方会把这一步圈进连错锁定的计数里，判在这里
  的话"账号已停用"就成了一次输错密码。
- `get_active(user_id)` —— 按 id 取一个当前可用的用户，返回 `AuthenticatedUser`。密码登录验完
  密码接着走这里，续签也走这里；停用和删号靠它生效。
- `role_ids_of(user_id)` —— 这个人挂着哪些角色。role 模块拿它去查菜单授权，本模块不判角色
  的状态。
- `count_with_role(role_id)` / `assign_role(role_id, user_ids)` / `unassign_role(...)` ——
  角色模块停用、删除角色前要问人数，分配角色时要挂人和摘人。`sys_user_role` 在本模块，那边
  不直接写它。`assign_role` 会跳过已经挂着的人，重复授权不报错：前端把已授权的人再勾一次撞主键
  的话，操作者收到的是"授权失败"，可他要的结果本来就已经成立了。
- `list_users(criteria, window)` 的 `UserListFilter` 带 `in_role` / `not_in_role` 两个筛选，
  角色模块的已分配 / 未分配用户列表走的就是它。翻页另传 `PageWindow`，不揉进筛选条件：导出
  要按同一套条件一页页扫完整张表，混在一起的话每翻一页都得把筛选条件整个复制一遍。
- `assigned_post_ids(post_ids)` —— 这批岗位里还有人挂着的那几个。post 模块停用、删除岗位前
  要问它，`sys_user_post` 在本模块。回 id 集合不回人数：调用方只要知道"能不能动"。
- `record_login(user_id, ip)` —— 记最后登录的 IP 和时间，自成一个事务。
- `ensure_super_admin(user_id)` / `is_super_admin(user_id)` —— 前者是门禁，不是超管就抛
  `NotSuperAdmin`；后者只回真假，给"超管能多看到一些"的接口用（租户下拉框就是），那种地方
  没有"进不去"这个结果，不该靠 try/except 走正常分支。

- `bindings_of(user_ids)` —— 一批人各自挂着的角色和岗位 id，两条查询。接口层拿它给响应里的
  `user` 补角色和岗位，一页一次问完，不逐行去查。只回 id：名字属于 role 和 post 上下文，
  本模块只有关联表。拼装在 `api/binding.py`，不在这一层——role 和 post 装配 service 时都要用
  `UserService`，用例再去 import 它们就成环了。
- `get_profile(user_id)` / `get_detail(user_id)` / `list_selectable(...)` / `list_by_dept(...)`
  / `post_ids_of(user_id)` —— 管理端的几条读。找不到人抛 `UserNotFound`（404），和令牌指向的
  账号没了那条（`SessionUserGone`，401 + 强制登出）分开：共用一个的话，管理员点开一个已被
  删掉的用户，自己会被踢回登录页。

`service.py` 的 `UserAdminService`，管理端的写用例，一次调用一个事务：

- `create(tenant_id, draft)` / `update(user_id, draft)` —— 建号和改号，角色和岗位整体覆盖。
- `delete(user_ids, operator_id=)` —— 软删一批，连角色和岗位关联一起清掉。
- `reset_password(user_id, password)` / `change_status(user_id, status)` /
  `assign_roles(user_id, role_ids)`。

`service.py` 的 `UserProfileService`，个人中心那三条写用例，一次调用一个事务：

- `update(user_id, ProfileDraft)` —— 改昵称、邮箱、手机号、性别。`ProfileDraft` 只有这四项，
  账号名、状态、部门、角色、岗位都不在里面：少收一个字段就少一条越权路径。
- `change_password(user_id, old_password=, new_password=)` —— 旧密码对不上抛
  `OldPasswordMismatch`，新旧相同抛 `PasswordUnchanged`，两条都是 400。从没设过密码的账号
  （`password` 是空串那个哨兵值）一律对不上，只能找管理员重置——放行的话，谁先拿一个空的旧
  密码打过来，谁就把那个账号占为己有了。
- `change_avatar(user_id, AvatarUpload)` —— 换头像。后缀不在
  `AVATAR_EXTENSIONS`（`bmp/gif/jpg/jpeg/png`，照抄 RuoYi `MimeTypeUtils.IMAGE_EXTENSION`）里
  就抛 `AvatarTypeRejected`（400），**判在传桶之前**：先传后判的话，被拒的那个文件已经躺在桶
  里了。`sys_user.avatar` 存的是文件记录的 id，不是那条 URL——私有桶的外链是每次现签的，存下来
  的几分钟后就打不开。

**它没有并进 `UserAdminService`**，不只是为了少几个依赖：那边每条写路径都先过
`_require_editable`，超管账号一律拦掉，而超管本人当然要能改自己的昵称和密码。合起来就得在每个
方法上开一个"是本人就放行"的口子，漏开一次就是一条越权。用户 id 一律由路由从会话里取，这一层
不认"请求体里的 userId"。

**读写分成两个类**，理由和 role、dept 那边一样：`UserService` 被 auth、role、post、menu 四个
模块依赖着，而写用例要问角色和岗位模块"勾中的这些还在不在"。塞进同一个类，那几个模块的对象
图会连带拖上一堆写侧的依赖，而且成环。

**装配也因此分在两处**：`dependencies.py`（`UserServiceDep`，谁都能 import）和
`api/deps.py`（`UserAdminServiceDep`，只有本模块的路由 import）。后者要 import 回
`role.dependencies` 和 `post.dependencies`，而那两个又 import `user.dependencies`——写在同一个
文件里就是一个 import 环。`tests/modules/user/test_wiring.py` 盯的就是这几根线。

**角色和岗位走 `ports.py` 的两个 Protocol**，不直接 import 对方的 service，同一条理由。
"这批角色能不能给这个人"整条判断在角色模块（`RoleService.ensure_assignable_to`）：超管角色
归谁管是角色上下文的规则，本模块不该知道 1 号角色特殊。

**头像落桶也走端口**（`ports.AvatarStore`），实现是 `api/avatars.py` 的 `OssAvatarStore`，
在 `api/deps.py` 里接上 `oss.dependencies` 的 `OssServiceDep`。oss 装配自己的 service 时要用
`UserService`（文件列表要把上传人 id 显示成账号名），用例直接 import 它就成环了。那条路要求的
是 `system:oss:upload`，个人中心这条一个权限码都不卡：换的是自己的头像。

**密码的两种形式都不出这个模块**：明文只到 `verify_credentials` / `hash_password` 为止，
哈希只到 `repository` 为止，调用方拿到的是 `AuthenticatedUser`（id / tenant_id / username /
nickname）。给出去实体的话，调用方迟早会自己读 `user.password` 或自己判 `status`，那两条规则
就散出去了。

现在的调用方是 `app/modules/auth/`（注册和登录）、`role` / `post` / `menu`（各自问一小块），
以及本模块的管理接口。

## 业务规则在哪

`service.py`：

- 账号名在租户内唯一。先查一遍，再靠唯一索引兜底——两个同名请求会一起通过查重，撞索引
  时按"账号名被占用"处理，不能让它变成 500。
- 注册时昵称初始等于账号名，注册表单没有这一项。管理端建号时昵称是必填的。
- 手机号、邮箱在租户内也不重复，但只在填了的时候查：没填的存 NULL，两行 NULL 不算冲突。
- 建号不给密码是允许的（先建号、后发初始密码），此时 `password` 列存空串这个哨兵值，
  **不是** `hash_password("")`——后者是一个合法的哈希，谁都能拿一个空密码登进那个账号。
- 超管账号（id=1）不许改、不许停、不许删；谁都不许删自己。
- 建号前先问 tenant 模块还有没有名额，人数由本模块自己数（用户表属于本上下文）。

`models.py` 上三条，都是长在表结构上的：

- `User.ensure_can_login()` —— 停用的账号不放行。所有登录方式（密码、短信、扫码）都必须过
  这一道。
- `User.mark_deleted()` —— 软删除的同时把账号名、邮箱、手机号改成 `原值#<id>`。不改的话被删
  的值会永久占着 `(tenant_id, username)` / `(tenant_id, email)` / `(tenant_id, phonenumber)`
  三条唯一索引，重新注册同名会撞 1062，而报错指向的那行业务查询根本看不见。MySQL 没有部分
  唯一索引，这是绕不过去的。归档后的邮箱不再是个能收信的地址、号码不再能收短信，那没关系：
  已删除的行不参与任何按邮箱或号码的查询。
- `User.is_super_admin` —— `id == SUPER_ADMIN_ID`（值是 1，对齐 RuoYi 的
  `TenantConstants.SUPER_ADMIN_ID`）。**只看 id，不查角色**：RuoYi 的接口鉴权走 `superadmin`
  角色 key，那是另一回事，这个判定用在"不许删掉/停用超管账号""超管跳过数据权限过滤"这类
  地方，那时还没到查角色那一步。角色模块落地后两者并存。

  `UserService.ensure_super_admin()` 把它包成一次校验，给"必须是平台方"的接口用（目前只有
  租户管理那两组，它们在权限点之外还挂了这道门）。它表达不了"运维角色也算平台方"，真要放开
  得先有平台管理员这个概念。

密码怎么算不在这里，在 `app/core/security.py`。

## 多租户

`tenant_id` 由 `app.infra.db.tenant.TenantScoped` 提供，当前租户放 ContextVar
（`app/core/tenant.py`）。

**租户条件由 `app/infra/db/scoping.py` 自动补，软删除要自己写**，所以 `repository.py` 里的
语句只带 `del_flag`：

```python
select(User).where(User.del_flag == DelFlag.EXISTS)
```

但这个模块的查询仍然显式带着 `tenant_id`，因为它们大多跑在**还没有租户上下文**的时候：
认证要先按租户查到人，才谈得上"当前租户是谁"。租户编号因此由调用方传进 `service.py`，
不读 ContextVar。自动补的那一条对它们是空转，重复的条件不影响结果。

## 导入导出

表格的编解码在 `app/core/excel/`，这里只管本模块那部分：行模型、字典文案、逐行落库。

- **行模型是契约。** `api/v1/schemas/user_export_row.py` 和 `user_import_row.py` 上的表头文案
  沿用 RuoYi 的 `SysUserExportVo` / `SysUserImportVo`，用户手上填好的老文件按它匹配列。
- **性别和状态在文件里是字典文案**（男 / 女、正常 / 停用），取自 `sys_user_sex` 和
  `sys_normal_disable`。导入时翻回值，翻不出来的当场变成这一行的错误；原始值（`0` / `1`）
  也认，老系统导出的文件里常常就是它。字典没配就回落到原始值，不让一个没初始化字典的部署
  导不出东西。
- **导出是本模块唯一不走 `R` 信封的响应**（xlsx 二进制没有信封可包）。端点写了
  `response_model=None` 并在 `responses` 里声明 content type，Swagger 上画的仍然是真实返回。
- **导出不收分页参数。** 收的是 `UserFilterQuery`（`UserListQuery` 就是它加分页），导出的是
  条件命中的全部数据。前端复用列表页的 query、照旧带着 current/size，会被忽略而不是 422。
  要"只导这几行"得传一批显式的 id，靠列表页翻到第几页定位不可靠。
- **一批一次查重、一次插入、一次提交**，失败明细带行号和原因回在响应体里。导入的 multipart
  请求体不进操作日志，这次导入发生了什么全靠这份响应体留痕。

### 批量写是怎么做的

逐行走 `create()` 每行要 7 条 SQL 加一次提交，一万行就是七万条。`_import_batch` 把它压到
一批（默认 500 行）三条查重 + 一次 `add_all` + 一次提交：

| 逐行 | 整批 |
| --- | --- |
| 每行查一次账号名在不在 | 一条 `IN` 查回整批的 |
| 每行查一次邮箱、手机号占没占 | 各一条 `IN` 查回整批的 |
| 每行一次全表 `count` 判租户名额 | 查一次，批内的增量往前推 |
| 每行两条 `DELETE` 清角色岗位关联 | 不发（导入的行不带这两样） |
| 每行 `refresh` 回读 `created_at` | 不发（导入只要计数） |

实测 20 行从 140 条 SQL 降到 22 条。

**初始密码一次导入只算一遍哈希。** bcrypt cost 12 一次 176ms，一行算一次的话 500 行是 88 秒，
而且是同步 CPU，跑在事件循环里——这段时间整个进程都在等，别的请求全部超时。这批账号的明文
密码本来就是同一个，算 500 遍只是得到 500 个不同的盐，除了耗时没换来任何东西：谁拿到库都能
用那个已知的默认密码试出这批账号，用不着比对哈希是否相同。哈希缓存在 service 实例上，而
service 是每请求一个，所以生命周期正好是一次导入。修完之后 500 行从 92 秒降到 0.26 秒。

端到端实测（内存 sqlite，含解析）：

| 行数 | 文件 | 耗时 | SQL |
| --- | --- | --- | --- |
| 500 | 19KB | 0.27s | 504 |
| 2000 | 58KB | 0.51s | 2016 |
| 10000 | 270KB | 1.68s | 10080 |

线性。真实 MySQL 上每条 `INSERT` 是一次网络往返，一万行大概十几秒，仍然是 `INSERT` 那部分
占绝大多数。

**`INSERT` 仍然是一行一条**，这是有意停在这里的：ORM 要把自增主键取回来，MySQL 又没有
`RETURNING`。真要合成 executemany 得走 Core `insert()`，而填审计列（`create_by` /
`create_dept`）和拦跨租户写入的监听器挂在 `before_flush` 上、只认 `session.new`，绕过去这三样
会静默消失。省一次往返换掉审计记录不划算。

几处边界：

- **文件自己内部的重复也拦**（两行填同一个邮箱）。整批插入要等 flush 才炸，那时分不清是哪
  一行；所以查重的记账本里同时记着库里占掉的和这一批前面几行占掉的。
- **被拒的行不占住它填的值**，否则第一行因为账号名重复被拒，会连累后面用同一个邮箱的行。
- **覆盖已有账号时，值本来就是他自己的不算冲突**，所以查重查的是"被谁占着"而不是"占没占"。
- **真撞上唯一索引就整批回滚、逐行重放一遍**（查重和插入之间有别的请求插了同名账号）。
  整批插入报不出是哪一行冲突的，而失败明细必须带行号才有用。
- **带了角色或岗位的行走逐行那条路**，整批那条不写关联表。
- **租户名额满了整个导入中断**，和单条建号撞上限的行为一致，不是逐行失败。已经提交的前几批
  留在库里，重传时那些行会报"账号名已被占用"。名额在整批攒完之后判一次，不是每行判一次：
  判定是单调的，最后一个能建就都能建，而每行判一次意味着每行查一遍 `sys_tenant`——那个查询
  按 `tenant_id` 列走、不是主键点查，identity map 拦不住。`tests/modules/user/test_admin_service.py`
  的 `test_the_tenant_row_is_read_once_for_the_whole_batch` 钉着这条。

### 初始密码

新建的账号统一用参数表里的 `sys.user.initPassword`（在参数管理页上按租户配，表里没这条才用
`USER_IMPORT_DEFAULT_PASSWORD` 兜底），覆盖已有账号时不动人家的密码——否则一次导入会把所有
老账号的密码打回初始值。

**这批账号共用同一个密码，拿到导入表就等于拿到全部账号，所以生产环境必须改掉默认值，
并要求本人首次登录后立即修改。** 真正的解法是"首次登录强制改密"，这个项目还没有，见下面的
已知缺口。

参数表那一次读在导入用例里做，不在装配处：租户上下文由 `CurrentUserDep` 设，而 FastAPI 不保证
先解析哪个依赖，装配时读到的会是随便哪家租户的初始密码。一次导入只读一遍，和那次 bcrypt 一样
缓存在 service 实例上。

两处都留空表示不设密码，导进来的账号登不进去，得管理员一个个重置。适合先建号、密码另发的流程。

### 和 RuoYi 不一样的地方

**导入结果回结构化数据**，不是 RuoYi 那段拼好的中文字符串：前端要按失败条数决定弹什么、
要把明细做成可复制的列表，拿一段文本做不到。

导入不认部门、角色、岗位列：它们要按名字反查 id，重名的部门到底进哪一个没有确定答案，
静默挑一个比导不进去更糟。导完在页面上分配。

## 数据权限

用户列表按 `dept_id` / `create_by` 过滤（RuoYi `SysUserMapper` 上就是这两列，"仅本人"认的是
建号的人），单条走 `_ensure_visible`，对应 `checkUserDataScope`。改号、重置密码、改状态、授权
角色都从 `_require_editable` 这一个口子进，批量删逐个校验。整套机制见
[`app/modules/permission/README.md`](../permission/README.md)。

**勾中的角色和岗位也过一道**：`ports.py` 那两个端口除了问"这批 id 在不在"，还问"够不够得着"
（`RoleCatalog.ensure_assignable_to` / `PostCatalog.ensure_assignable`），对应 RuoYi
`insertUserRole` / `insertUserPost` 里那两句 `selectRoleCount` / `selectPostCount` 校验。判定
在对方模块里做，本模块只判存在性——那两张表的归属列在对方那边。少了这道，数据范围限在本部门
的管理员能把别的部门的岗位、别人建的角色挂到人身上，绕开数据权限把权限发出去。

**个人中心那几条不受影响**，它们按主键读写自己那一行，走的是没标数据权限的路径（RuoYi 在同一个
位置用 `DataPermissionHelper.ignore(...)`）。反过来说：**别把管理端的用例入口搬到个人中心去
用**，数据范围不是"全部"的人会因此改不了自己的资料。`UserService.get_profile` 和
`get_managed_profile` 分成两个就是为了让这条线明确 —— 前者查自己，不校验；后者查别人，校验。

## 已知缺口

- **换头像不删旧的那个文件**（RuoYi 也不删）。换一次桶里多一条没人引用的记录，只占空间。
- **头像只按后缀判，不看内容**。改名成 `.png` 的文件照样传得上去；这一条挡的是误传。
- **回给前端的 `avatar` 是文件 id，不是地址**（`GET /profile`、用户列表都一样）。RuoYi 用
  `@Translation(OSS_ID_TO_URL)` 在序列化时换成 URL，本项目还没有那一层，前端拿 id 去
  `/resource/oss/listByIds` 换。刚换完头像那次是例外，`POST /profile/avatar` 直接回 `imgUrl`。
- `dept_id` / `avatar` 没有外键，`sys_dept` 和 `sys_oss` 分属别的上下文，跨上下文不拉外键。
- `tenant_id` 没有指向 `sys_tenant` 的外键，那张表还没建。默认值 `'000000'` 是 RuoYi 的默认租户。
- `fe995a5c583b_seed_initial_users.py` 显式初始化 id=1 的超级管理员和两个数据权限测试账号；
  `SUPER_ADMIN_ID = 1` 与种子数据保持一致，不依赖自增分配。
- **"租户管理员"还没有。** RuoYi 用 `admin` 这个角色 key 区分它和全局超管（`superadmin`），
  跟角色模块一起做。
- **id 用 MySQL 自增，RuoYi 用的是雪花**（`idType: ASSIGN_ID`，建表语句里 `user_id` 没有
  `auto_increment`）。列宽按雪花留成了 `BIGINT`，所以导得进去，但导完自增计数器会被 19 位的
  雪花 id 顶上去，之后新建的用户也拿 19 位 id。真要导存量数据得先处理这一点。
- 主键列名是 `user_id`，Python 属性名是 `id`。列名是数据契约（导入、DBA 手写 SQL、RuoYi 那堆
  现成脚本都认它），属性名只影响代码可读性。
- 账号名的字符集没有约束（`mark_deleted` 依赖注册时禁掉 `#`），要在 schema 层补。
- 邮箱统一按去空白 + 小写落库（`app/core/emailaddr.py`），收邮箱的请求体都挂着它。从 RuoYi
  导存量数据时，`c8d2f1a6b930` 那条迁移会自动做这件清洗，但**同一租户下两行都没删、邮箱又
  一样的数据要人工先处理**，留谁的没有确定答案，那条迁移在这种库上直接失败。手机号那条
  （`a3f9c15d7e26`）一样：去空白、空串转 NULL、已删除的行归档，撞号码的活账号要人工先处理。
