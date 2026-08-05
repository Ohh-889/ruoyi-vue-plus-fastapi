# role

角色上下文。对应 RuoYi 的 `sys_role`、`sys_role_menu`、`sys_role_dept`。

目前只有表结构，加上菜单模块要用到的那几个查询。角色的增删改、数据权限范围
（`data_scope`）都还没做。

## 对外入口

`service.py` 的 `RoleService`，外部模块只调它，不碰 `models.py` / `repository.py`。模块
还没有 HTTP 接口，装配在模块根上的 `dependencies.py`。

- `menu_ids_of_user(user_id)` —— 这个人通过角色拿到了哪些菜单。停用和已删除的角色不算数。
- `menu_selection(role_id)` —— 一个角色勾着哪些菜单，外加 `menu_check_strictly`。
- `menu_in_use(menu_id)` —— 还有没有角色绑着这个菜单，删菜单前问一次。
- `unbind_menus(menu_ids)` —— 菜单被删时解除绑定。**不提交**，由调用方那个用例一起提交。

调用方是 `app/modules/menu/`。

## 授权查询为什么分两步

"这个人有哪些菜单"在 RuoYi 里是一条三表子查询（`sys_user_role` → `sys_role` →
`sys_role_menu`）。这里拆成两步：先问 user 模块要角色 id（`sys_user_role` 属于那个上下文），
再在本模块查菜单 id。两次都走索引，换来的是不跨上下文读表。

## 已知缺口

- **没有角色管理接口。** 建角色、改角色、分配菜单和数据权限都还没有，只能靠初始数据和
  手工 SQL。
- **`data_scope` 只有列，没有生效逻辑。** 数据权限过滤（本部门、本部门及以下、仅本人）
  还没接进查询。
- `menu_ids_of_user` 每次都查库，没有缓存。RuoYi 把权限串缓存在登录会话里，菜单一改要
  等换发令牌才生效；这里选了每次查，代价是每次 `/getRouters` 多两条小查询。
