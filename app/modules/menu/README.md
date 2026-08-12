# menu

菜单与权限点上下文。对应 RuoYi 的 `sys_menu` 和 `SysMenuController`。

一条 `sys_menu` 记录同时是三样东西：前端路由表里的一条路由（`M` 目录 / `C` 菜单）、后台
菜单树上的一个节点、以及一个权限标识（`F` 按钮，只有 `perms` 有意义）。

## 对外入口

`service.py` 的 `MenuService`，外部模块只调它，不碰 `models.py` / `repository.py`。

HTTP 接口都在 `/api/v1/system/menu` 下，路径沿用 RuoYi 的驼峰写法，前端不用改：

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/getRouters` | 当前登录者的前端路由表 |
| GET | `/list` | 菜单列表（平铺） |
| GET | `/{menuId}` | 菜单详情 |
| GET | `/treeselect` | 菜单下拉树 |
| GET | `/roleMenuTreeselect/{roleId}` | 菜单树 + 该角色已勾中的节点 |
| GET | `/tenantPackageMenuTreeselect/{packageId}` | 同上，用于租户套餐；`packageId` 传 0 表示新建 |
| POST | `` | 新增菜单 |
| PUT | `` | 修改菜单 |
| DELETE | `/{menuId}` | 删除一条 |
| DELETE | `/cascade/{menuIds}` | 批量删除，同时解除角色绑定 |

`/getRouters` 只要求登录；其余接口两道门一起卡，和 RuoYi 一样：权限码（`MenuPerm`，
`@SaCheckPermission("system:menu:*")`）加角色。改菜单那几条只认超管，看菜单那几条放开到
租户管理员——菜单是全平台共用的那一份，改坏了所有租户一起进不了后台，而租管要照着菜单树给
自己家的角色授权。

## 查询接口按调用者的授权裁剪

`/getRouters`、`/list`、`/treeselect`、`/roleMenuTreeselect` 四条回的都不是全量：超管拿全部，
其余人只看得见 `sys_role_menu` 授权给他的那些（`MenuService._granted_menu_ids`）。对齐 RuoYi
`SysMenuServiceImpl.selectMenuList(bo, userId)` 里那句 `inSql(buildMenuByUserSql)`。租管进得来
这几条，不裁的话他看得见全平台的菜单配置。

两处刻意不跟着裁：

- **`/roleMenuTreeselect` 的 `checkedKeys`。** 那是这个角色现在的授权事实，不是可见性问题。
  少回一个的话界面上显示成没勾，租管一保存就把它连带撤掉了。所以树上没有、却勾着的节点是
  正常现象。
- **`/tenantPackageMenuTreeselect` 整条。** 接口只有超管进得来，而套餐圈的是"这家租户能用
  什么"，跟配置的人自己被授权了什么无关。

`perms_of(user_id, unrestricted=)` 没有自己的接口，是给 user 模块的 `/system/user/getInfo`
用的：这个人手里有哪些权限标识，前端按钮级的显隐按它算。`unrestricted` 是超管，直接给
`*:*:*`——按角色算的话，装完系统第一个人进去满屏按钮都是灰的。目录那种没有权限标识的节点
（`perms` 是 NULL 或空串）不进结果，混一个空串进去等于凭空多出一条谁都匹配不上的权限。

## 菜单是全平台共享的

`sys_menu` 继承 `AuditedBase` 而不是 `TenantBase`：菜单不属于任何租户，所以查询里一个租户
条件都没有。谁能看到哪些菜单由两层决定——租户套餐（`sys_tenant_package.menu_ids`）圈出
这家租户能用的范围，角色（`sys_role_menu`）圈出这个人能用的范围。

表上也没有软删除，删了就是删了，和 RuoYi 一致。

## 业务规则在哪

- `models.py` —— 一条记录在前端长成什么样：`route_name` / `router_path` /
  `component_info` / `is_menu_frame` / `is_inner_link`。这几个属性算出来的东西不进数据库，
  改它们等于改前端渲染。
- `tree.py` —— 组树（`build_forest`）、翻译成路由表（`build_routers`）、翻译成下拉树
  （`build_tree_select`）。纯计算，不碰数据库，测试里直接调。
- `service.py` —— 写入时的四条校验：同级不重名、外链地址必须是 http(s)、路由地址和路由名
  不冲突、上级不能是自己。删除时的两条：不能留下孤儿子菜单、还被角色绑着的不让删。

路由冲突为什么要拦：两条 `name` 相同的路由，前端注册在后的会把先注册的顶掉，点进去打开
的是另一个页面，后端一切正常，没有任何地方报错。

## 组树时父节点缺失怎么办

两处结论相反，都是刻意的：

- **路由表**（`build_forest`）丢掉够不着父节点的那一支。按角色过滤之后子菜单常常没有父
  菜单，把它挂到顶级上的话，`path` 不以 `/` 开头，前端渲染出来的地址是错的。
- **下拉树**（`build_tree_select`）让它自己当根。按名称筛之后命中的节点本来就够不着父节点，
  丢掉的话界面上是一棵少了几支的树，而且看不出为什么少。

## 跨模块的三条线

菜单自己只管 `sys_menu`，另外三张表各归各的模块，全部走对方的用例入口：

- `role` 的 `RoleService` —— 谁通过角色拿到了哪些菜单、一个角色勾着哪些、菜单还有没有人
  绑着、以及删菜单时解绑。`sys_role_menu` 在那边。
- `user` 的 `UserService.role_ids_of` —— 一个人挂着哪些角色。`sys_user_role` 在那边。
- `tenant` 的 `TenantService.package_menu_selection` —— 套餐里配了哪些菜单。

批量删除的两次写（删菜单、解绑）共用同一个会话，落在同一个事务里，由 `delete_cascade`
一起提交。

## 已知缺口

- **改父菜单不校验会不会成环。** 只拦了"上级是自己"，把 A 挂到自己的子孙 B 下面查不出来，
  组树时那一支会整个脱离。RuoYi 也一样。
- **`perms` 没有唯一约束**，两条菜单可以配同一个权限标识，和 RuoYi 一致。
- **删菜单不清租户套餐里的残留 id。** 套餐用一列字符串记它包含哪些菜单
  （`sys_tenant_package.menu_ids` = `"1,100,101"`）。删掉 101 号菜单时，`sys_role_menu` 里的
  绑定会跟着删，但那列字符串还写着 `101`，没人去改。

  现在看不出毛病：界面问"该勾哪几个"时，`find_checked_ids` 会拿这串 id 去菜单表查一遍，101
  已经不在表里，自然勾不上。风险在以后——万一有新菜单又拿到 101 这个 id（InnoDB 的自增值
  在某些重启后会退回 `max(id)+1`），这个套餐就凭空多出一个从没配过的菜单，和解绑
  `sys_role_menu` 防的是同一件事。

  没顺手清是因为它是字符串：得把每个套餐读出来、切开、去掉几个再拼回去写回，还不能按子串
  替换（`101` 会匹配上 `1010`）。RuoYi 也没清。套餐管理落地时一起做。
- `MenuResponse` 的 `children` 恒为空数组，和 SysMenuVo 一样：列表和详情返回的是平铺结构，
  树由前端按 `parentId` 自己组。
