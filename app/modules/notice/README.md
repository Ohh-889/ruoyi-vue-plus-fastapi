# notice

通知公告上下文。对应 RuoYi 的 `sys_notice` 和 `SysNoticeController`。

一条公告属于一个租户，没有别的归属关系，也不引用别的表。

## 对外入口

`service.py` 的 `NoticeService`，外部模块只调它，不碰 `models.py` / `repository.py`。目前还没有
别的模块调它。

HTTP 接口都在 `/api/v1/system/notice` 下，路径沿用 RuoYi 的写法，前端不用改：

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/list` | 公告分页列表 |
| GET | `/{noticeId}` | 公告详情 |
| POST | `` | 新增公告 |
| PUT | `` | 修改公告 |
| DELETE | `/{noticeIds}` | 删除，逗号分隔可批量 |

每条接口卡一个权限码（`NoticePerm`），取值逐字对齐 RuoYi 的
`@SaCheckPermission("system:notice:*")`。菜单和按钮权限点（`107`、`1036`~`1039`）在初始菜单数据
里已经有了。

## 业务规则在哪

公告本身没有不变量：标题不查重（同一天发两条同名的维护通知是正常的），类型和状态都是固定
取值，由 `constants.py` 的两个枚举卡住。`service.py` 里只有两条口径：

- 批量删除里出现库里没有的 id 时抛 404，整批都不删。RuoYi 那边是静默跳过，但批量删是从列表页
  勾出来的，勾中的公告已经不在库里说明这一页数据过期了，静默成功会让操作者以为删掉了别的东西。
- 按创建人筛选时，账号名在用户表里查不到就返回空列表，而不是回全量——回全量会让操作者以为
  筛选没生效。RuoYi 的 `lqw.eq(createBy, null)` 拼出来也是一条都不匹配。

`status` 是"正常 / 关闭"，不是 `app/shared/enums.py` 里那个"启用 / 停用"。取值范围一样，含义
不同，所以本模块自己定义 `NoticeStatus`。关闭的公告仍留在列表里，只是不再对外展示——展示端
还没有，见下面的缺口。

## 创建人这条线

列表和详情里的 `createByName` 是创建人的**账号名**（`sys_user.user_name`），不是昵称，和 RuoYi
的 `USER_ID_TO_NAME` 翻译一致。公告表上只有审计列 `create_by`，名字每页查一次用户表补上。

按创建人筛选走的是反方向：先拿账号名换用户 id，再比对 `create_by`。两步都走 user 模块的用例
入口（`UserService.usernames_of` / `id_of_username`），本模块一行用户表查询都没写。

账号注销之后，它发过的公告仍然显示原来的账号名——这里和 RuoYi 不一样，那边的逻辑删除会让
`createByName` 变成空。公告是要追溯的记录，创建人显示成空之后就查不出当初是谁发的了。

## 新增之后推一条实时消息

对应 RuoYi `add` 里那句 `SseMessageUtils.publishAll`，推的文本一样是 `[类型] 标题`，WebSocket
和 SSE 的在线用户都收得到（`send_to_all` 不区分传输方式）。

`[类型]` 里的中文名和 RuoYi 一样查字典 `sys_notice_type`（`DictDataService.label_of`），不在本模块
写死一份：那个 label 是能在后台改的数据，留第二份的后果是改完之后列表页跟着变、推送不变，而且
不报错。查的是字典模块那份缓存，命中时不打库。

**只推给本租户**：`send_to_all` 不带租户号是所有租户都收得到，那会把这个租户的公告标题推到别人
的屏幕上。为此实时推送那层加了租户维度——连接登记时记下 `tenant_id`，群发按它过滤，跨实例转发
的消息里也带着它（`app/infra/realtime/`）。RuoYi 没有这一层，它的 `publishAll` 在多租户部署下是
串租户的。

三处和 RuoYi 不一样：

- 建的时候就是关闭状态的不推。关闭意味着不对外展示，推出去等于绕开了这个状态。
- 推送失败只记日志，不影响这次新增。公告已经提交了，回 500 会让操作者以为没建成功，再点一次
  就是两条公告。查字典要读 redis，所以它也在同一个 `try` 里。
- 字典里没配这个类型码时推纯标题。RuoYi 的 `getDictLabel` 取不到回空串，拼出来是 `[] 标题`，
  那个空方括号在用户屏幕上看着像 bug。

## 和 RuoYi 的其他差异

- **列表支持按 `status` 筛。** RuoYi 收了这个参数但没往 where 里拼，传了等于没传。
- **`notice_content` 是 LONGTEXT，RuoYi 是 longblob。** 内容本来就是文本，用 blob 存会让库里的
  公告没法直接查看和检索，容量两者一样。
- **正文长度上限 65535 字符**（`NOTICE_CONTENT_MAX_LENGTH`）。RuoYi 不校验，列又是 4GB 容量的
  longblob，一次请求就能把内存和带宽吃满。

## 已知缺口

- **没有前台展示接口。** RuoYi 也没有，公告怎么给普通用户看是各家自己接的。加的时候记得只回
  `status = 0` 的。
- **没有导出接口**，和 RuoYi 一致（`SysNoticeController` 本来就没有 `/export`）。
- **没有数据权限过滤。** 本项目的自动拼接只做了租户隔离，所以进得来的人看得见本租户全部公告。
- **接口只回类型码，不回中文名。** 和 RuoYi 前端的行为一致：前端拿 `"1"` / `"2"` 去查字典
  `sys_notice_type`（`GET /system/dict/data/type/sys_notice_type`）自己渲染。
- 没有软删除列，和 RuoYi 一致：删公告就是真删。
