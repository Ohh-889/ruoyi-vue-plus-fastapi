# user

用户上下文。对应 RuoYi 的 `sys_user`，但只承担"用户是谁"，角色、部门、菜单各自是别的上下文。

当前有表结构和用例两层，还没有自己的 HTTP 接口。

## 对外入口

`service.py` 的 `UserService`，外部模块只调它，不要 import `models.py` / `repository.py`：

- `create(tenant_id=, username=, password=)` —— 建一个用户，返回落库后的 id。密码在这里
  哈希，明文不往下走。一次调用一个事务。
- `count_in_tenant(tenant_id)` —— 租户下还活着的用户数。租户模块判人数上限要用它。
- `verify_credentials(tenant_id=, username=, password=)` —— 只比对密码，对得上返回用户 id，
  否则抛 `BadCredentials`。**不判账号状态**：调用方会把这一步圈进连错锁定的计数里，判在这里
  的话"账号已停用"就成了一次输错密码。
- `get_active(user_id)` —— 按 id 取一个当前可用的用户，返回 `AuthenticatedUser`。密码登录验完
  密码接着走这里，续签也走这里；停用和删号靠它生效。
- `record_login(user_id, ip)` —— 记最后登录的 IP 和时间，自成一个事务。

**密码的两种形式都不出这个模块**：明文只到 `verify_credentials` 为止，哈希只到 `repository`
为止，调用方拿到的是 `AuthenticatedUser`（id / tenant_id / username / nickname）。给出去
实体的话，调用方迟早会自己读 `user.password` 或自己判 `status`，那两条规则就散出去了。

现在的调用方是 `app/modules/auth/`（注册和登录）。用户自己的增删改查接口随后台管理一起做。

## 业务规则在哪

`service.py`：

- 账号名在租户内唯一。先查一遍，再靠唯一索引兜底——两个同名请求会一起通过查重，撞索引
  时按"账号名被占用"处理，不能让它变成 500。
- 昵称初始等于账号名，注册表单没有这一项。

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

`tenant_id` 由 `app.infra.db.tenant.TenantScoped` 提供，当前租户放 ContextVar。

**隔离条件要查询自己写**，没有全局过滤器：

```python
select(User).where(
    User.tenant_id == require_current_tenant_id(),
    User.del_flag == DelFlag.EXISTS,
)
```

自动追加条件在 join、子查询和关系加载里行为不一致，出问题时表现是"某几行莫名其妙查不到"。
这两个条件收敛在 `repository.py`，查询语句就是那么几条。

租户编号由调用方传进 `service.py`，不读 ContextVar：注册发生在登录之前，那时调用链上还没有
租户上下文。接了租户中间件之后，接口层从上下文取值再传进来，这一层不用改。

## 已知缺口

- **没有自己的接口层**，用户管理的增删改查随后台管理一起做。
- `create_by` / `update_by` / `create_dept` 只建了列，不自动填 —— 还没有"当前登录用户"上下文。
  接了登录之后补一个 `before_flush` 监听器，表不用改。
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
