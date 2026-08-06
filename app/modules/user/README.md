# user

用户上下文。对应 RuoYi 的 `sys_user`，但只承担"用户是谁"，角色、部门、菜单各自是别的上下文。

当前有表结构、用例，以及 RuoYi `SysUserController` 里除 Excel 之外的全部接口。

## 对外入口

HTTP。路径沿用 RuoYi 的驼峰写法，前端不用改；权限点模块接入前，除 `getInfo` 外都只允许超级
管理员调用（`getInfo` 是每个登录用户都要打的接口，挡了谁都进不去）。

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
| GET | `/system/user/` | 新增表单的角色候选（不带 id 的那条） |
| GET | `/system/user/{userId}` | 详情 + 角色和岗位候选 |

列表支持账号、昵称、状态、手机号、创建时间、部门子树、用户 id 筛选，以及
`orderByColumn/isAsc` 白名单排序。兼容 RuoYi 的 `pageNum/pageSize` 和
`params[beginTime]` / `params[endTime]`，同时保留本项目前端使用的 `current/size`。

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
- `list_users(criteria)` 的 `UserListFilter` 带 `in_role` / `not_in_role` 两个筛选，角色模块
  的已分配 / 未分配用户列表走的就是它。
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

**读写分成两个类**，理由和 role、dept 那边一样：`UserService` 被 auth、role、post、menu 四个
模块依赖着，而写用例要问角色和岗位模块"勾中的这些还在不在"。塞进同一个类，那几个模块的对象
图会连带拖上一堆写侧的依赖，而且成环。

**装配也因此分在两处**：`dependencies.py`（`UserServiceDep`，谁都能 import）和
`api/deps.py`（`UserAdminServiceDep`，只有本模块的路由 import）。后者要 import 回
`role.dependencies` 和 `post.api.deps`，而那两个又 import `user.dependencies`——写在同一个
文件里就是一个 import 环。`tests/modules/user/test_wiring.py` 盯的就是这几根线。

**角色和岗位走 `ports.py` 的两个 Protocol**，不直接 import 对方的 service，同一条理由。
"这批角色能不能给这个人"整条判断在角色模块（`RoleService.ensure_assignable_to`）：超管角色
归谁管是角色上下文的规则，本模块不该知道 1 号角色特殊。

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
- `User.mark_deleted()` —— 软删除的同时把账号名改成 `原名#<id>`。不改名的话被删的账号名会
  永久占着 `(tenant_id, username)` 唯一索引，重新注册同名会撞 1062，而报错指向的那行业务
  查询根本看不见。MySQL 没有部分唯一索引，这是绕不过去的。
- `User.is_super_admin` —— `id == SUPER_ADMIN_ID`（值是 1，对齐 RuoYi 的
  `TenantConstants.SUPER_ADMIN_ID`）。**只看 id，不查角色**：RuoYi 的接口鉴权走 `superadmin`
  角色 key，那是另一回事，这个判定用在"不许删掉/停用超管账号""超管跳过数据权限过滤"这类
  地方，那时还没到查角色那一步。角色模块落地后两者并存。

  `UserService.ensure_super_admin()` 把它包成一次校验，给还没有权限点可挂的管理接口用
  （目前只有 auth 的强退别人）。**这是角色模块落地前的过渡**：它表达不了"运维角色也能强退"，
  只能是"除了 1 号账号谁都不行"，粗，但不会放错人。角色模块接上之后，那些接口换掉挂的依赖
  就行，这个方法留给它本来的用途。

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

## 已知缺口

- **Excel 的三条还没迁**：`POST /export`、`POST /importData`、`POST /importTemplate`。项目里
  还没有任何 Excel 设施，也没装 openpyxl；导出还会引入本项目第一个非 `R` 信封的响应（文件流），
  导入要做逐行校验和失败明细。等做导入导出这件事本身时一起补。
- **数据权限还没有。** RuoYi 的 `checkUserDataScope` 会挡住"看别的部门的人"，本项目还没有
  数据权限模块，所以这些接口目前是租户内全可见，只靠超管门禁挡着。角色的 `dataScope` 已经
  存下来了，缺的是把它翻译成查询条件的那一层。
- **注册出来的账号没有创建人。** `create_by` / `create_dept` 由当前操作者上下文自动填，而注册
  发生在登录之前，那时没有操作者，这几列留空。
- `dept_id` / `avatar` 没有外键，`sys_dept` 和文件表都还没建。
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
- 邮箱没有唯一约束。要做"邮箱登录"就得给 `(tenant_id, email)` 加唯一索引，但那样从 RuoYi 导入
  重复邮箱的存量数据会失败，得先清洗。
- **手机号、邮箱是明文存的**，和 RuoYi 一致。有个保法/等保要求就得自己上落库加密，注意加密列
  只能等值查，而且导数据、写迁移脚本这些绕开 ORM 的路径都要跟着改。
