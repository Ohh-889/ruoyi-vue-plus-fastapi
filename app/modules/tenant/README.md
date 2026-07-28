# tenant

租户上下文。对应 RuoYi 的 `sys_tenant` 和 `sys_tenant_package`。

当前只有表结构那一层，还没有对外接口，也**没有测试**。

## 对外入口

暂无。接口和用例随租户管理一起做。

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

- **没有接口层、没有 repository、没有 service，也没有测试。**
- **`expire_time` 是不带时区的 `DATETIME`**，和审计字段一样取数据库服务端时区。`is_expired()`
  的 `now` 必须和写库时同一个时区，跨时区部署会差出几个小时且不报错。
- **`package_id` 指向 `sys_tenant_package`，没有外键**；`sys_user.tenant_id` 指向
  `sys_tenant.tenant_id`，也没有外键。跨模块的约束会把两个模块的 schema 焊死，将来拆服务时得
  先拆约束，RuoYi 全项目也没建过外键。完整性由用例保证。
- **`menu_ids` 存成逗号分隔的字符串**，规范做法是关联表。保持这个形状是为了和 RuoYi 的存量数据
  以及前端提交的格式对得上。真要改的话，前端和导入脚本都要跟着动。
- **没有初始化数据。** RuoYi 的 `sys_tenant` 里有一条 `000000` 的管理组租户，得有迁移或初始化
  命令把它建出来，否则 `TenantScoped` 的默认值指向一个不存在的租户。
- 状态枚举 `TenantStatus` 和 `UserStatus`、`DeptStatus` 取值完全一样。第三次重复了，要不要抽到
  一处可以定了。
