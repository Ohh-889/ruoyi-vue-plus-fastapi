# dept

部门（组织架构）上下文。对应 RuoYi 的 `sys_dept`。

当前只有表结构那一层，还没有对外接口。

## 对外入口

`service.py` 的 `DeptService`，外部模块只调它，不碰 `models.py` / `repository.py`：

- `name_of(dept_id)` —— 部门名。没有部门、部门被删都返回空串，不抛异常：调它的是登录流程，
  为一个只用来显示的名字让人登不进来不值当（`sys_user.dept_id` 本来就允许为空）。

现在的调用方是 `app/modules/user/`：登录时把名字塞进 `AuthenticatedUser`，一路进会话，
操作日志的 `dept_name` 从会话取，不再查库。代价是调岗后要等换发令牌才更新，和昵称一样。

## 对外入口

暂无。接口和用例随组织架构管理一起做。外部模块要用到部门数据时走那时的 `service.py`，不要
import `models.py`。

`sys_user.dept_id` 指向这张表，但**没有外键**，也没有跨模块 import——只是存了个 id。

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

`models.py` 上三条，都长在树结构上：

- `Dept.attach_to(parent)` —— 挂到某个父部门下，同时改 `parent_id` 和 `ancestors`。挂到自己
  或自己的子孙下面会抛 `DeptCycle`。传 `None` 表示挂到根。
- `Dept.descendants_filter()` —— 查所有子孙的条件。**别自己拼 `LIKE`**：写成
  `LIKE '0,100%'` 的话，`ancestors` 是 `'0,1000'` 的行也会中，1000 号部门的下级会被算进
  100 号里。分隔符必须参与匹配。
- `Dept.path` —— 本部门的直接下级应该有的 `ancestors` 值。

RuoYi 查子树用 `find_in_set(dept_id, ancestors)`，结果一样但用不上索引，而且 sqlite 没这个
函数，测试跑不了。

## 已知缺口

- **没有接口层、没有 repository、没有 service。**
- **移动部门时子孙的 `ancestors` 没人重算。** `attach_to()` 只改自己这一行。整棵子树的重算
  属于用例，跟 `service.py` 一起做，那时要在一个事务里做完。
- **同一父部门下部门名没有唯一约束**，和 RuoYi 一致（它靠 service 里查重）。并发创建能插进
  两个同名部门。没加约束是因为软删除后重建同名部门是常见操作，加了唯一约束会撞——和
  `sys_user` 那边是同一个问题，但部门删除是低频操作，不值得为它引入改名归档那套。
- `leader` 指向 `sys_user.user_id`，没有外键，那是另一个上下文的表。
- `ancestors` 没建索引。部门表通常几百行，全表扫描无所谓；长到需要索引时注意 utf8mb4 下
  `varchar(500)` 是 2000 字节，加上 `tenant_id` 还在 3072 的上限内。
- **停用父部门时子部门怎么办没定**（RuoYi 是不级联，只在查询时判断祖先状态）。
