# tenant

租户上下文。对应 RuoYi 的 `sys_tenant` 和 `sys_tenant_package`。

当前有表结构和用例两层，还没有自己的 HTTP 接口。登录页那个租户下拉框
（`GET /auth/tenant/list`）的路由在 auth 模块，挑哪几家的规则在这里。

## 对外入口

`service.py` 的 `TenantService`，外部模块只调它，不要 import `models.py` / `repository.py`：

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

现在的调用方是 `app/modules/auth/`（注册、登录，以及 `GET /auth/tenant/list`）和
`app/modules/menu/`（套餐的菜单树）。租户管理的增删改查随后台管理一起做。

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

- **没有接口层。** 租户管理的增删改查还没做。
- **下拉框不分页也不缓存**，每次都全表扫一遍 `sys_tenant`。行数是"这个部署有几家企业"，
  真到了要分页的量级，前端的下拉框本身也得先换成搜索框。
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
