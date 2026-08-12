# dept

部门（组织架构）上下文。对应 RuoYi 的 `sys_dept`，`SysDeptController` 的接口全部迁完。

## 对外入口

`service.py` 里有两个类，读写分开：

### `DeptService`（查询）

别的模块调的是它：

- `name_of(dept_id)` / `names_of(dept_ids)` —— 部门名。没有部门、部门被删都返回空串，不抛
  异常：调它的是登录流程，为一个只用来显示的名字让人登不进来不值当（`sys_user.dept_id` 本来
  就允许为空）。
- `subtree_ids(dept_id)` —— 部门和它所有子孙的 id，含自己。用户、岗位列表按归属部门筛选时用。
- `get` / `list_depts` / `list_excluding_subtree` / `list_enabled` / `tree` —— 管理端那几个
  查询接口背后的用例。
- `checked_ids(dept_ids, leaf_only=)` —— 把一批授权到的部门 id 收成部门树上该勾中的那些：滤掉
  已经删掉的，`leaf_only` 开着时只留末级节点。角色的数据权限回显用它。

`app/modules/user/` 登录时把部门名塞进 `AuthenticatedUser`，一路进会话，操作日志的
`dept_name` 从会话取，不再查库。代价是调岗后要等换发令牌才更新，和昵称一样。

### `DeptAdminService`（增删改）

- `create` / `update` / `delete`，一次调用一个事务。写完回读一次，新增和修改返回的东西和
  `GET /{deptId}` 一模一样（带上级部门名和负责人名），前端保存完不用再拉一次。

**分成两个类是被依赖方向逼的**，不是为了 CQRS 好看：停用和删除要先问"这个部门下还有没有
人、有没有岗位"，而 user 和 post 模块装配自己的 service 时又要用部门查询。两件事塞进同一个
类，对象图就成了环，连测试里都构造不出来。

## 跨模块的三条线

都走 `ports.py` 里声明的 Protocol，实现是对方模块那个**只碰自己表**的窄入口，在
`dependencies.py` 接上。用不了对方的 `service.py`：那两个 service 自己就依赖部门查询，接过来
直接成环。

| 要什么 | 端口 | 实现 |
| --- | --- | --- |
| 负责人 id → 昵称 | `UserNames` | `user/directory.py` 的 `UserDirectory` |
| 部门下还有没有人 | `DeptOccupancy` | `user/occupancy.py` 的 `UserDeptOccupancy` |
| 部门下还有没有岗位 | `DeptOccupancy` | `post/occupancy.py` 的 `PostDeptOccupancy` |

昵称是**整批查一次**（`_leader_names`），列表接口不会为每一行去问一遍 user 模块。

## HTTP 接口

全部挂在 `/api/v1/system/dept`，每条卡一个权限码（`DeptPerm`），取值逐字对齐 RuoYi 的
`@SaCheckPermission("system:dept:*")`：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/list` | 部门列表，平铺返回，前端按 `parentId` 组树 |
| GET | `/list/exclude/{deptId}` | 同上，去掉这个部门和它的子孙。选上级部门的下拉框用 |
| GET | `/deptTree` | 部门下拉树 |
| GET | `/optionselect` | 没停用的部门。`deptIds` 可重复传，也可以逗号分隔 |
| GET | `/{deptId}` | 详情，带上级部门名 |
| POST | `/` | 新增 |
| PUT | `/` | 修改，id 在 body 里 |
| DELETE | `/{deptId}` | 软删除 |

## 树怎么存

两份数据描述同一棵树：

| 列 | 内容 | 用来 |
| --- | --- | --- |
| `parent_id` | 父部门 id，根是 `0` 不是 NULL | 查直接下级 |
| `ancestors` | 从根到父的 id 列表，`"0,100,101"` | 一条 SQL 查出整棵子树 |

冗余存 `ancestors` 是因为数据权限过滤每个请求都要跑一次"这个人能看到哪些部门"，只有
`parent_id` 的话得递归展开。代价是两份数据可能对不上，所以：

**只能用 `attach_to()` 改，不要分别给 `parent_id` 和 `ancestors` 赋值。** 改一个漏一个的话，
按 `ancestors` 查子树的地方和按 `parent_id` 查直接下级的地方会给出两套互相矛盾的结果，两边
都不报错。

## 业务规则在哪

树结构本身的三条在 `models.py`：

- `Dept.attach_to(parent)` —— 挂到某个父部门下，同时改 `parent_id` 和 `ancestors`。挂到自己
  或自己的子孙下面会抛 `DeptCycle`。传 `None` 表示挂到根。
- `Dept.descendants_filter()` —— 查所有子孙的条件。**别自己拼 `LIKE`**：写成
  `LIKE '0,100%'` 的话，`ancestors` 是 `'0,1000'` 的行也会中，1000 号部门的下级会被算进
  100 号里。分隔符必须参与匹配。
- `Dept.path` —— 本部门的直接下级应该有的 `ancestors` 值。

RuoYi 查子树用 `find_in_set(dept_id, ancestors)`，结果一样但用不上索引，而且 sqlite 没这个
函数，测试跑不了。

增删改那几条在 `DeptAdminService`：

- 新增：同一上级下不能重名；上级必须存在，且不能是停用状态。
- 修改：同上的重名校验（排除自己）；上级不能是自己或自己的子孙；改了上级的话整棵子树的
  `ancestors` 一起重写；停用前下面不能还有启用的子部门和用户；启用时把停用的祖先一起启用。
- 删除：默认部门（id 100）不让删；下面还有子部门、用户、岗位都不让删。

## 数据权限

部门列表按当前账号的可见范围过滤（对应 RuoYi `SysDeptMapper` 上的 `@DataPermission`，判归属的
列是 `dept_id` 自己），单条走 `DeptService.ensure_visible`（对应 `checkDeptDataScope`）。整套
机制见 [`app/modules/permission/README.md`](../permission/README.md)。

校验点四处，比 RuoYi 多一处：

| 位置 | 校验对象 | RuoYi |
| --- | --- | --- |
| `DeptService.get_within_scope` | `dept_id` | `SysDeptController.getInfo` |
| `DeptAdminService.update` | `dept_id` | `SysDeptController.edit` |
| `DeptAdminService.delete` | `dept_id` | `SysDeptController.remove`，同样排在业务校验之后 |
| `DeptAdminService._require_parent` | `parent_id` | `updateDept` 里只在改上级那一支查，这里连新增一起 |

最后一条挡的是挂靠越权：把部门挂到一个自己看不见的上级下面，等于凭空开一条通往那棵子树的路。
新增走的是同一个洞，所以一起挡了。

**写操作要清 `sys_dept_and_child` 缓存**（`cache.py`），漏了的话调整完组织架构，数据权限还按旧
的树算，最长错 30 天。

## 已知缺口

- 暂无。
