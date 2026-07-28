# tenant

租户上下文。对应 RuoYi 的 `sys_tenant` 和 `sys_tenant_package`。

当前有表结构和用例两层，还没有自己的 HTTP 接口。

## 对外入口

`service.py` 的 `TenantService`，外部模块只调它，不要 import `models.py` / `repository.py`：

- `ensure_usable(tenant_id)` —— 租户存在、没停用、没过期。登录和续签令牌都要过这一道，
  放在校验账号密码之前：租户停掉之后，它名下的人该看到"租户已停用"，而不是一个账号一个
  账号地试出密码是对的、但进不去。
- `ensure_can_accept_new_user(tenant_id, current_user_count)` —— 在上面那三条之外再判人数
  上限。人数由调用方数好传进来，用户表属于 user 上下文，这一层不查它。

现在的调用方是 `app/modules/auth/`（注册和登录）。租户管理的增删改查随后台管理一起做。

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
一个编号，第一次查询就会读到上一个租户的全部数据。撞唯一索引正是想要的结果。

## 业务规则在哪

`models.py` 上三条：

- `Tenant.ensure_usable()` —— 停用抛 `TenantDisabled`，过期抛 `TenantExpired`。两者分开是因为
  前端要引导到不同的地方，一个找管理员、一个去续费。
- `Tenant.is_expired(now)` —— `expire_time` 为空表示永不过期。
- `Tenant.ensure_can_add_account(current_count)` —— `account_count` 为 `-1` 表示不限。直接拿它
  比大小的话，任何租户加第一个用户就会被挡下。

`TenantPackage.menu_id_list` 把逗号分隔的 `menu_ids` 解析成 id 列表。

## 已知缺口

- **没有接口层。** 租户管理的增删改查、`/auth/tenant/list` 那个登录页下拉框都还没做。
- **人数上限在并发下会超一两个**：两个请求拿到同一个当前人数一起通过。要严格卡住得锁租户行，
  代价是每次建用户都串行化。
- **`expire_time` 是不带时区的 `DATETIME`**，和审计字段一样取数据库服务端时区。`is_expired()`
  的 `now` 必须和写库时同一个时区，跨时区部署会差出几个小时且不报错。
- **`package_id` 指向 `sys_tenant_package`，没有外键**；`sys_user.tenant_id` 指向
  `sys_tenant.tenant_id`，也没有外键。跨模块的约束会把两个模块的 schema 焊死，将来拆服务时得
  先拆约束，RuoYi 全项目也没建过外键。完整性由用例保证。
- **`menu_ids` 存成逗号分隔的字符串**，规范做法是关联表。保持这个形状是为了和 RuoYi 的存量数据
  以及前端提交的格式对得上。真要改的话，前端和导入脚本都要跟着动。
- `55c723a4ee4b_seed_initial_tenant.py` 初始化 `000000` 管理组租户，使 `TenantBase` 的默认
  租户编号与部门、用户 seed 数据对应。
