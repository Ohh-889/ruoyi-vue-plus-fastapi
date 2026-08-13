# post

岗位上下文。对应 RuoYi 的 `sys_post` 和 `SysPostController`。

一个岗位属于一个部门，人和岗位是多对多（`sys_user_post`，那张表在 user 模块）。

## 对外入口

`service.py` 的 `PostService`，外部模块只调它，不碰 `models.py` / `repository.py`。跨模块用得
最多的两条：

- `views_of(post_ids)` —— 按 id 取岗位，停用的也回。user 模块拿它给响应里的 `user.posts` 补
  名字，那是回显某个人挂着什么，不是给他挑新的，所以不能像 `options` 那样滤掉停用的。
- `existing_ids(post_ids)` —— 这批 id 里哪些是还在的岗位。user 模块给人挂岗位前问它。

另外还有一个窄入口 `occupancy.py` 的 `PostDeptOccupancy`：

- `exists_in_dept(dept_id)` —— 这个部门下还有没有岗位。调用方是部门模块的删除用例：部门删掉
  之后岗位就指向一个不存在的部门了，而 `sys_post.dept_id` 没有外键，数据库不会拦。

它没有并进 `PostService`，因为 `PostService` 自己要用部门模块（查部门名、按归属部门筛选），
部门模块的写用例又要用这条判断，接在一起两边的装配互相 import 会成环。窄入口只碰 `sys_post`
一张表，谁都能 import。

HTTP 接口都在 `/api/v1/system/post` 下，路径沿用 RuoYi 的驼峰写法，前端不用改：

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/list` | 岗位分页列表 |
| GET | `/optionselect` | 岗位下拉框（按部门或按 id） |
| GET | `/deptTree` | 归属部门的下拉树 |
| GET | `/{postId}` | 岗位详情 |
| POST | `` | 新增岗位 |
| PUT | `` | 修改岗位 |
| DELETE | `/{postIds}` | 删除，逗号分隔可批量 |
| POST | `/export` | 按筛选条件导出 xlsx |

每条接口要求的权限标识声明在 `constants.py` 的 `PostPerm`，取值逐字对齐 RuoYi
`SysPostController` 上的 `@SaCheckPermission`：

| 接口 | 权限标识 |
| --- | --- |
| `/list`、`/deptTree` | `system:post:list` |
| `/optionselect`、`/{postId}` | `system:post:query` |
| `POST ``` | `system:post:add` |
| `PUT ``` | `system:post:edit` |
| `DELETE /{postIds}` | `system:post:remove` |
| `/export` | `system:post:export` |

挂在路由的 `dependencies=[require_perm(...)]` 上，不在签名里：它只拦不返值。校验怎么做的见
`app/modules/permission/README.md`。

`/deptTree` 和部门模块的 `/system/dept/deptTree` 查的是同一棵树，留着是因为 RuoYi 的岗位管理页
调的就是这个路径。树由 `DeptService` 算，本模块一行部门查询都没写；对外契约（查询参数和响应）
仍在本模块自己的 `api/v1/schemas/` 里声明，不 import 部门模块的 schema——那是部门模块对它调用
方的契约，跟着它变等于把两个模块的发版绑死。

## 业务规则在哪

全在 `service.py`：

- 岗位名只在**同一个部门内**不重复。两个部门各有一个"经理"是正常的。
- 岗位编码在**整个租户内**不重复。它是岗位在导入数据和对接接口里的标识，两个部门配出同一个
  编码之后没人分得清那批数据说的是哪一个。
- 岗位下还有人挂着时，既不让停用也不让删。停用等于把这个岗位从所有下拉框里摘掉，而挂着它的人
  还在。两种情况抛的是不同的异常，因为对外文案不一样：点"停用"却收到"不允许删除"，操作者会
  以为自己点错了按钮。
- 批量删除里出现库里没有的 id 时抛 404，整批都不删。RuoYi 那边是静默跳过，但批量删是从列表页
  勾出来的，勾中的岗位已经不在库里说明这一页数据过期了，静默成功会让操作者以为删掉了别的东西。

下拉框两条路的口径不一样，都是 RuoYi 的行为：按部门取时停用的岗位也回（岗位管理页在用，看得见
才知道某个岗位为什么选不了），按 id 取时只回正常的（用户表单回显，停用的岗位不该再出现在可选
项里）。

## 数据权限

列表和导出在 `repository.py` 标了 `_DATA_SCOPE`（`dept_id` / `create_by`，对应 RuoYi
`SysPostMapper` 上的 `@DataPermission`）。按 id 走的那几条 RuoYi 没管，这里管：详情、修改、
删除进 `PostService._ensure_visible`，够不着回 403，语义对齐别的模块的 `checkXxxDataScope`。
排在存在性校验之后，否则打错一个 id 会报成没权限。

新增和改归属还要判一次新部门：判据是**写完之后自己还看得见这个岗位**，做法是先把行写进事务
再问一次 `count_visible`，不通过就不提交。数据范围限在本部门的人因此塞不进别人的部门 ——
那边的管理员会在自己的列表里看到一个不知道谁建的岗位。用的不是"这个部门看不看得见"：岗位的
可见性除了部门还认 `create_by`，"仅本人"那档的人一个部门都够不着，按部门判会连自己的岗位都
建不出来。

给人挂岗位前 user 模块调 `ensure_assignable`，对应 RuoYi `insertUserPost` 里的 `selectPostCount`
校验，够不着就是 403。它不判存在性：那一条由调用方判，报的是"选中的岗位不存在，请刷新后重试"，
混进来的话一个打错的 id 会被说成越权。

**`views_of` 是刻意不过滤的**：它回答"这个人身上挂着什么"，挂着的岗位在界面上凭空少一个，比
看见一个别的部门的岗位名更糟（RuoYi 的 `selectPostsByUserId` 同样没标 `@DataPermission`）。
`optionselect` 按部门取那条走列表同一套查询，跟着过滤。

## 部门有两种筛法

列表接口的 `deptId` 和 `belongDeptId` 不是一回事：前者只查这一个部门的岗位，后者连子部门一起查
（`DeptService.subtree_ids` 展开）。两个都传时以 `deptId` 为准，和 RuoYi 一致。

`belongDeptId` 指向的部门不存在或已删除时返回空列表，而不是回全量——回全量会让操作者以为筛选
没生效。

## 导出

`POST /export` 回的是 xlsx 文件流，本模块只有这一条不走 `R` 信封。表头和列顺序沿用 RuoYi
`SysPostVo` 上的 `@ExcelProperty`，两边导出的文件对得上；`deptName` 在那边没标注解，所以文件里
只有 `部门id` 这一列，没有部门名。

筛选项和 `/list` 是同一套（`PostFilterQuery`，列表的 query 就是它加上分页），但不收 current/size：
导的是条件命中的全部数据，收下来也不生效，只会让 Swagger 上多出两个填了没用的参数。

状态导的是字典文案不是编号，取自 `sys_normal_disable`，和列表页显示的是同一份：部署方改了字典
文案导出跟着变。字典里没配这一项时回落到原始值。

## 跨模块的两条线

- `dept` 的 `DeptService` —— 部门名（列表和详情的 `deptName`）、归属部门的子树。
- `user` 的 `UserService.assigned_post_ids` —— 这批岗位里还有人挂着的那几个。`sys_user_post`
  在那边，本模块不查它。

导出还多一条：`dict` 的 `DictDataService` —— 状态文案。

## 已知缺口

- **删岗位不用清 `sys_user_post`**：有人挂着的岗位一开始就删不掉，不存在残留。
- **岗位编码没有唯一约束**，靠用例查重，和 RuoYi 一致。并发建两个同编码的岗位能一起插进去。
- `dept_id` 指向 `sys_dept.dept_id`，没有外键，那是另一个上下文的表。
