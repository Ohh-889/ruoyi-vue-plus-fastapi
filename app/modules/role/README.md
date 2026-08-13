# role

角色上下文。对应 RuoYi 的 `sys_role`、`sys_role_menu`、`sys_role_dept` 和 `SysRoleController`。

## 对外入口

读写分成两个类，装配都在模块根上的 `dependencies.py`（放这里而不是 `api/deps.py`：menu 模块
要拿 `RoleServiceDep`，跨模块 import 对方的 `api/` 是不允许的）。

`service.py` 的 `RoleService` —— 查询，menu 模块调的就是它：

- `menu_ids_of_user(user_id)` —— 这个人通过角色拿到了哪些菜单。停用和已删除的角色不算数。
- `menu_selection(role_id)` —— 一个角色勾着哪些菜单，外加 `menu_check_strictly`。
- `menu_in_use(menu_id)` —— 还有没有角色绑着这个菜单，删菜单前问一次。
- `unbind_menus(menu_ids)` —— 菜单被删时解除绑定。**不提交**，由调用方那个用例一起提交。
- `list_roles` / `options` / `get` / `dept_tree` —— 角色管理页要的几条查询。
- `keys_of_user(user_id)` —— 这个人拿到了哪些角色标识，前端的 `hasRole` 判断用它。停用的
  角色不算数。
- `assignable_to(user_id, only_enabled=)` —— 建号 / 授权表单的角色候选，顺带标出这个人已经
  挂着哪几个（`assigned`）。`user_id` 给 None 表示还没有具体的人。**超管角色只对超管本人
  可见**：留在候选里的话，一次保存就能把它挂到普通账号上，而做这件事只需要"能编辑用户"。
  `only_enabled` 为假时连停用的角色一起回，授权回显要它——某个人身上挂着的停用角色在界面上
  凭空消失的话，保存一次就被摘掉了。
- `views_of(role_ids)` —— 按 id 取角色，停用的也回。user 模块拿它给响应里的 `user.roles` 补
  名字，那是回显某个人挂着什么，不是给他挑新的，所以不能像 `options` 那样滤掉停用的。
- `ensure_assignable_to(role_ids, user_id=)` —— 上面那条规则的写侧版本，user 模块建号和授权前
  走它。不存在的 id 抛 `RoleNotFound`，超管角色抛 `SuperAdminRoleNotAssignable`。判断留在本
  模块而不是 user 那边：超管角色归谁管是角色上下文的规则，user 不该知道 1 号角色特殊。

`service.py` 的 `RoleAdminService` —— 增删改和用户授权。分成两个类是被依赖方向逼的：写用例要
问 user 模块"这个角色下还有没有人"，而查询这一路被 menu 模块依赖着，塞进同一个类会让 menu 的
对象图连带拖上一堆写侧的依赖。

HTTP 接口都在 `/api/v1/system/role` 下，路径沿用 RuoYi 的驼峰写法，前端不用改：

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/list` | 角色分页列表 |
| GET | `/optionselect` | 角色下拉框 |
| GET | `/authUser/allocatedList` | 已分配用户列表 |
| GET | `/authUser/unallocatedList` | 未分配用户列表 |
| PUT | `/authUser/cancel` | 取消单个用户授权 |
| PUT | `/authUser/cancelAll` | 批量取消授权 |
| PUT | `/authUser/selectAll` | 批量授权 |
| GET | `/deptTree/{roleId}` | 数据权限的部门树 + 已勾中的节点 |
| PUT | `/dataScope` | 修改数据权限 |
| PUT | `/changeStatus` | 修改角色状态 |
| POST | `/export` | 按列表条件导出 xlsx |
| POST | `` | 新增角色 |
| PUT | `` | 修改角色 |
| DELETE | `/{roleIds}` | 删除，逗号分隔可批量 |
| GET | `/{roleId}` | 角色详情 |

每条接口卡一个权限码（`RolePerm`），取值逐字对齐 RuoYi 的 `@SaCheckPermission("system:role:*")`。
授权那几条（`authUser/*`）跟着角色自己的 list / edit 走，不另开一组码。

`authUser/cancelAll` 和 `authUser/selectAll` 的参数在**查询串**上而不是请求体里，因为 RuoYi
这两条用的是 `@RequestParam` 而不是 `@RequestBody`。

`/export` 是**唯一不走 `R` 信封**的一条：xlsx 是二进制文件，没有信封可包。筛选条件和 `/list`
是同一套（`RoleListQuery`），一页一页取、一页一页写，整张表不进内存。表头文案抄的是 RuoYi
SysRoleVo 上那几个 `@ExcelProperty`，两边导出的文件对得上；`flag` 和 `superAdmin` 在那边没标
注解，所以也不导出。

## 业务规则在哪

全在 `RoleAdminService`：

- 角色名和角色标识在整个租户内各自不重复。标识尤其重要：它是权限判定真正认的东西，两个角色
  配出同一个之后，"这个人有没有 X 权限"会因为命中哪一行而给出两种答案。
- 超级管理员角色（`role_id = 1`）不能改、不能停用、不能删。
- 业务角色不能占用 `superadmin` / `admin` 这两个内置标识，内置角色自己的标识也不能被改走。
- 角色下还有人挂着时，既不让停用也不让删。两种情况抛的是不同的异常，因为对外文案不一样：
  点"停用"却收到"不允许删除"，操作者会以为自己点错了按钮。
- 操作者不能给自己加减角色。改完他自己的权限就变了，而这次请求是靠改之前的权限放行的——最
  典型的是管理员把自己从管理员角色里摘出去，然后再也进不来。
- 批量删除里出现库里没有的 id 时抛 404，整批都不删。RuoYi 那边是静默跳过，但批量删是从列表页
  勾出来的，勾中的角色已经不在库里说明这一页数据过期了，静默成功会让操作者以为删掉了别的
  东西。

## 保存角色不碰数据权限

`PUT /system/role` 只写名称、标识、排序、状态、备注和菜单授权，`data_scope` 和
`dept_check_strictly` 由 `PUT /system/role/dataScope` 单独改。RuoYi 那边靠 MyBatis-Plus 的
`updateById` 跳过 null 字段拿到同样的效果，这里写成显式的：跟着保存一起写的话，编辑一次角色就
把已经配好的数据范围重置回默认值了。

菜单和部门授权都是**整体覆盖**，先删后插而不是算差集：前端提交的是一整棵树的勾选状态，差集算
错会留下几条没人发现的多余权限。

## 三条跨模块的线

- `user` 的 `UserService` —— 角色下有多少人（`count_with_role`）、已分配/未分配用户列表
  （`list_users` 加 `in_role` / `not_in_role` 两个筛选）、挂人和摘人（`assign_role` /
  `unassign_role`）。`sys_user_role` 在那边，本模块不查它。
- `dept` 的 `DeptService` —— 数据权限那棵部门树，以及把授权到的部门 id 收成树上该勾中的那些
  （`checked_ids`）。
- `menu` 反过来调本模块，拿"谁有哪些菜单"和角色的菜单勾选状态。

`deptTree` 这条为什么由角色这边编排，而菜单那条 `roleMenuTreeselect` 由菜单那边编排：部门模块
被 user 模块依赖着，user 又被本模块依赖，`dept → role` 这条边会让对象图成环。菜单模块没有这个
约束，所以按对称的写法放在了它自己那边。

## 授权查询为什么分两步

"这个人有哪些菜单"在 RuoYi 里是一条三表子查询（`sys_user_role` → `sys_role` →
`sys_role_menu`）。这里拆成两步：先问 user 模块要角色 id（`sys_user_role` 属于那个上下文），
再在本模块查菜单 id。两次都走索引，换来的是不跨上下文读表。

## 授权穿梭框里的手机号和邮箱按权限脱敏

`authUser/allocatedList` 和 `unallocatedList` 回的是 user 模块那批人，`AuthUserResponse` 上这
两个字段标了 `Sensitive`，声明的权限和 user 模块自己那份列表一样是 `system:user:edit`。

两边回的是同一批人的同一批字段，只在 user 那边标等于留了个从角色授权页绕过去看明文的口子。
规则见根 `README.md` 的"响应字段脱敏"。

同一条理由，`avatar` 上标的翻译声明也和 user 那份一样，回出去的是访问地址不是文件 id。**对照表
得这两条路由自己备**（`api/v1/routes.py` 的 `provide_avatar_urls`）：它们走的是
`UserService.list_users`，不过 user 模块那个加载器，漏备的话设了头像的人那一行序列化就抛。

## 和 RuoYi 的差异

- **失败不走 `R.fail` + HTTP 200。** RuoYi 的重名、已分配这类错误回的是 200 加一个 `fail` 信
  封，这里抛领域异常，由 `exceptions.py` 那张映射表转成 409 加固定文案。成功响应的字段名和结构
  一字不差，错误的表现形式按本项目的约定走。
- **新增回 201 而不是 200，并且带上落库后的角色**（RuoYi 是 `R<Void>`）。修改、改状态、改数据
  权限同样把改完的行带回来，省掉前端一次回查。
- **`cleanOnlineUserByRole` 没有对应实现。** RuoYi 改完角色要遍历所有在线 token 把相关用户踢下
  线，因为它把权限串缓存在了登录会话里。这里 `menu_ids_of_user` 每次都查库，权限改动下一次请求
  就生效，不需要踢人。
- **未分配用户列表也认 `status` 筛选。** RuoYi 那条 SQL 漏了它。前端的授权穿梭框不发这个参数，
  所以实际行为一致。
- **导出分页取数，RuoYi 一次查全表。** 表头和列顺序一致。分页用 offset，所以导出期间有人增删
  角色时页边界上可能重复或漏掉一行；换成按 id 游标能避免，但那样就不支持按任意列排序了，而导出
  要跟着列表页的排序走。这里的翻页是取数方式，不是对外参数：`/export` 收的
  `RoleFilterQuery` 没有 current/size，导的是条件命中的全部数据。
- **导出的状态文案查字典表，数据范围用常量表。** 和 RuoYi 一致：它的 `status` 标的是
  `dictType = "sys_normal_disable"`，`dataScope` 标的是写死的 `readConverterExp`。数据范围的
  取值由枚举定死，加一项要连过滤逻辑一起改，不是部署方配得出来的东西。

## 数据权限

两件事，别混起来看：

1. **角色配着别人的数据范围。** `data_scope` + `sys_role_dept` 是配置，签发令牌时被读进会话，
   解析成具体的部门 id（`modules/permission/data_scope.py`）。
2. **角色自己也受数据权限管。** 角色列表按 `create_dept` / `create_by` 过滤（RuoYi
   `SysRoleMapper` 上就是这两列：角色行不属于哪个部门，判的是建它的人属于哪个部门），单条走
   `_ensure_visible`，对应 `checkRoleDataScope` 在 `SysRoleController` 里那五个调用点 ——
   详情、改角色、分配数据权限、改状态、删角色，都从 `RoleService.get` 和
   `RoleAdminService._require_editable` 这两个口子进。

第二件挡的是"越权给别人的角色配一个更宽的数据范围"，那等于绕过第一件给自己开路。同一个理由，
`ensure_assignable_to`（user 模块建号、授权前问它）在超管角色和存在性之外还判一次可见性，对应
RuoYi `insertUserRole` 里的 `selectRoleCount` 校验：够不着的角色不能拿来授权，否则把别人建的
角色发出去，就等于把它带的数据范围也发出去了。三道判断的顺序是超管、存在性、数据权限。

**改完数据权限、删完角色要清 `sys_role_custom` 缓存**（`cache.py`），漏了的话改动最长 30 天不
生效。
