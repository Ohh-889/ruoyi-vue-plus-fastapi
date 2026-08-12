# permission

授权上下文。对应 RuoYi 的 `SysPermissionServiceImpl` + sa-token 的 `StpInterface`。

回答三个问题：**这个账号有哪些授权**、**这组授权满不满足某个要求**，以及**他能看见哪些数据**。
授权数据本身不归它管——权限标识长在 `sys_menu.perms` 上（menu 模块），角色标识长在
`sys_role.role_key` 上（role 模块），数据范围长在 `sys_role.data_scope` 上，这里只做汇总和判定。

一个 HTTP 接口都没有，所以没有 `api/`。

## 权限存在哪里

**存在会话里，签发令牌时算好一次。** 请求路径上不查库。

```
登录 / 续签
  └─ AuthService._issue()
       └─ PermissionService.authority_of(user_id)     ← 这里查库，几条走索引的小查询
            ├─ UserService.is_super_admin(user_id)
            ├─ MenuService.perms_of(user_id, unrestricted=…)   → permissions
            ├─ RoleService.keys_of_user(user_id)               → roles
            └─ RoleService.data_scopes_of(user_id)             → data_scopes
       └─ 写进 AuthSession，随访问令牌存进 redis

每个请求
  └─ get_current_session() 解令牌时已经把 AuthSession 读出来了
       ├─ require_perm(...) 直接读 session.permissions，零额外查询
       └─ DataScopeService.resolve(...) 把 data_scopes 解析成具体的部门 id
```

抄的是 RuoYi 的形状（它把 `LoginUser.menuPermission` 塞进 sa-token 的 token session），
但**省掉了它那层 5 秒 Caffeine**：那层缓存是为了挡住"一个请求里重复读 session"，而
FastAPI 的依赖在一次请求内只解析一次，`AuthSession` 天生只读一次。

sa-token 自己不存权限。`StpInterface` 的 javadoc 写着"框架默认不对数据进行缓存"，存哪、
怎么失效全是使用者的选择——所以这里没有照抄 RuoYi 的那部分。

### 下发给前端的必须是同一份

`/system/user/getInfo` 和 `/auth/getUserInfo` 都**原样回会话里那一份**，不重新查库。RuoYi 也
是这样（`userInfoVo.setPermissions(loginUser.getMenuPermission())`）。

改成查库看着更"实时"，实际是把真相来源劈成两个：前端按查出来的那份显隐按钮，后端按会话里
那份放行。管理员刚给谁加了权限，他刷新页面按钮就亮了，一点却是 403——按钮亮着接口不通，
最难查的那一类。两条接口各有一条测试盯着这件事。

## 授权变更多久生效

**最迟到下一次续签。** `_issue` 是登录和续签共用的，每次换发访问令牌都会重算一遍授权，
所以过期窗口就是 `AUTH_ACCESS_TOKEN_EXPIRE_MINUTES`。

RuoYi 的做法是改完角色**把人踢下线**（`cleanOnlineUserByRole` 扫全部在线 token 再
`logoutByTokenValue`）。没有照抄，两个原因：它是 O(在线用户数) 的 redis 全量扫描，代码自己
标着"谨慎操作"；而且用户正在填的表单会跟着没掉——他要的是多一个按钮能点，不是重新登录。

### 已知缺口

想让授权变更**立刻**生效，还差一步：改角色菜单授权、改用户角色之后，按用户找到他所有在线
会话，原地重算 `AuthSession.permissions`。反向索引现成的，在 `auth/repository.py`：

```
auth:online:user:<租户>:<用户>   该用户所有 sid
auth:device:<sid>               这台设备的两张令牌摘要
```

所以是 O(该用户设备数) 两跳，不需要 RuoYi 那种全量扫描。没有现在就做，是因为触发点在
role / user 的写用例里，那边 import 本模块会成环（`role → permission → menu → role`），
要先把刷新那一侧拆成一个只依赖 redis 的文件。等"改完权限要立刻生效"成为真需求再做。

## 数据权限

权限码回答"能不能改部门"，回答不了"能不能改**这个**部门"。后者靠数据权限，对应 RuoYi 的
`PlusDataPermissionHandler` + `ISysDataScopeService`（bean 名 `sdss`）。

分四层，跨了三个目录：

| 层 | 位置 | 对应 RuoYi |
| --- | --- | --- |
| 解析结果 + 上下文 | `core/data_scope.py` | —— |
| 拼 SQL 条件 | `infra/db/data_scope.py` | `@DataPermission` / `@DataColumn` |
| 把六种范围解析成具体 id | 本模块 `data_scope.py` | `ISysDataScopeService` |
| 越权校验 | 各模块的 `ensure_visible` | `checkXxxDataScope` |

解析和执行必须分开：拼条件那层在 `infra/`，而 `infra/` 不许 import 业务模块，所以解析完的结果
只能落在 `core/`。

**和 RuoYi 唯一的行为差别在时机。** 它在每条 SQL 编译时用 SpEL 惰性求值，本项目在请求入口解析
一次——拼条件那段是同步代码，里面 await 不了。超管、租户管理员、以及任意一个角色是"全部数据
权限"时一条查询都不发。

两处子查询带 redis 缓存（TTL 30 天，和 RuoYi 的 `#30d` 一致）。**每份缓存的读写和失效整个待在
拥有那份数据的模块里**，本模块只是调用方：

- `sys_dept_and_child:<部门>` —— `dept/cache.py`，部门增删改时整片清
- `sys_role_custom:<角色>` —— `role/cache.py`，改数据权限和删角色时按 id 清

RuoYi 是拆开的（`@Cacheable` 在 sdss 上、`@CacheEvict` 在两个 ServiceImpl 上），没照抄：那是
Spring 注解摆出来的位置，跟着抄的话"这份缓存什么时候新、什么时候旧"要翻两个模块才说得清。

### 新写查询要注意的

数据权限**不是自动的**，和租户条件相反：要过滤的语句自己在 repository 里标一次
`apply_data_scope(stmt, _DATA_SCOPE)`。RuoYi 也只标了一部分 mapper 方法——全表自动补的话，
登录第一步查用户就会被这个人自己的数据权限拦住。

**按主键读写自己那一行的路径不要标**，个人中心就是靠这一点不受影响的（RuoYi 在同一个位置用
`DataPermissionHelper.ignore(...)`）。

## 对外入口

`service.py` 的 `PermissionService.authority_of(user_id)`，调用方只有 auth 的签发流程。
`data_scope.py` 的 `DataScopeService.resolve(...)` 同理，调用方只有 auth 解析令牌那一步。

`matcher.py` 是纯函数，谁都能 import：

- `has(owned, required)` —— 这组标识里有没有覆盖得住 `required` 的
- `satisfies(owned, required, mode=)` —— 一组要求满不满足，`AND` / `OR`

### 匹配语义

对齐 sa-token 的 `SaFoxUtil.vagueMatch`：`*` 通配**任意长度的一段字符**，不是"一个冒号
分段"，整串匹配。

| 持有 | 要求 | 结果 |
| --- | --- | --- |
| `system:user:list` | `system:user:list` | ✅ 精确 |
| `*:*:*` | `system:user:list` | ✅ 超管 |
| `system:*` | `system:user:list` | ✅ **段数不同照样命中** |
| `system:user:*` | `system:role:list` | ❌ |

按分段实现会漏掉第三行，而它只在配了通配授权的部署上才复现。前端 skyroc-admin 的按钮显隐
必须用同一套规则，判得不一样的表现是"按钮灰着但接口调得通"。

## 校验挂在哪

`require_perm` / `require_role` 在 **`auth/dependencies.py`**，不在本模块。

那里是 auth 给外部模块的入口（`CurrentUserDep` 和只剩租户那几条在用的 `SuperAdminDep` 都在
那儿），而且本模块的 `dependencies.py` 不能 import auth——auth 要用它算权限，反过来会成环。

用法见 `app/modules/post/api/v1/routes.py`：

```python
@router.get(
    "/list", response_model=R[Page[PostResponse]], dependencies=[require_perm(PostPerm.LIST)]
)
async def list_posts(query: ..., service: PostServiceDep) -> R[Page[PostResponse]]: ...
```

挂在 `dependencies=` 而不是签名里：它只拦不返值，写进签名会留下一个没人用的参数。真要用
身份的端点照常声明 `CurrentUserDep`——**身份进签名，权限进 dependencies**。

不写成自定义装饰器，因为装饰器拿不到 `Depends` 注入的会话，包一层还会动 endpoint 的签名
（FastAPI 靠 `inspect.signature` 生成校验和 OpenAPI），测试也没有 `dependency_overrides`
的口子。同一条判据下 `@oper_log` 走的是相反方向：它要看返回值和耗时，只能用自定义
`APIRoute`。

## 权限码写在哪

**各模块自己的 `constants.py`**，不建全局权限码表——一张列着所有模块所有权限的表会变成谁都
不敢删的文件，还把各模块的发版绑死（同不集中放路由、不建全局错误码表的理由）。

```python
# app/modules/post/constants.py
class PostPerm(StrEnum):
    LIST = "system:post:list"
    ...
```

不写字面量：同一个码同时存在于代码、`sys_menu.perms`、前端三处，字面量意味着改一处另外两处
静默失配，症状是按钮永远点不动而没有任何报错。

### 已知缺口

代码里的码和 `sys_menu.perms` 还没有对账。`require_perm` 已经把码贴在依赖函数的
`__perm_codes__` 上（`require_role` 对应 `__role_keys__`），剩下的是拿扫出来的码和迁移种子
数据做双向 diff：代码有种子无 = 死码（该失败），种子有代码无 = 还没接进接口（警告）。

扫的时候**要递归**。FastAPI 0.140 起 `include_router` 是惰性的，`app.routes` 里躺着的是
`_IncludedRouter` 而不是展开的 `APIRoute`，直接遍历一条都取不到：

```python
def walk(routes):
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        elif (inner := getattr(route, "original_router", None)) is not None:
            yield from walk(inner.routes)
```

这段的可用性由 `tests/modules/permission/test_route_scan.py` 盯着，升级 FastAPI 把内部结构
换掉时会当场红掉，而不是等对账脚本某天悄悄扫出 0 条。
