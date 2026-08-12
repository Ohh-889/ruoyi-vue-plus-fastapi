# dict

数据字典上下文。对应 RuoYi 的 `sys_dict_type` / `sys_dict_data` 和那两个 Controller。

字典是"前端要显示的枚举"的唯一出处：后端接口回 `status: "0"`，前端拿 `sys_normal_disable` 查出
"正常"和该用什么标签色。加一个枚举取值不用发版，改字典数据就行。

一条字典数据属于一个字典类型，两张表靠 `dict_type` 这个字符串关联，不建外键——类型改名时两张表
要一起改，有外键反而挡住这次改名。都属于租户，都不使用逻辑删除。

## 对外入口

`service.py` 的 `DictTypeService` 和 `DictDataService`，外部模块只调它们，不碰 `models.py` /
`repository.py` / `cache.py`。目前还没有别的模块调它们。

HTTP 接口在 `/api/v1/system/dict` 下，路径沿用 RuoYi 的写法，前端不用改：

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/type/list` | 字典类型分页列表 |
| GET | `/type/optionselect` | 字典类型下拉框，不分页 |
| GET | `/type/{dictId}` | 字典类型详情 |
| POST | `/type` | 新增字典类型 |
| PUT | `/type` | 修改字典类型 |
| DELETE | `/type/{dictIds}` | 删除，逗号分隔可批量 |
| DELETE | `/type/refreshCache` | 清空本租户的字典缓存 |
| POST | `/type/export` | 导出字典类型，xlsx |
| GET | `/data/list` | 字典数据分页列表 |
| GET | `/data/type/{dictType}` | **按类型取字典数据，前端最常打的那个** |
| GET | `/data/{dictCode}` | 字典数据详情 |
| POST | `/data` | 新增字典数据 |
| PUT | `/data` | 修改字典数据 |
| DELETE | `/data/{dictCodes}` | 删除，逗号分隔可批量 |
| POST | `/data/export` | 导出字典数据，xlsx |

`/data/type/{dictType}` 只要求登录（`CurrentUserDep`），所有用户都得用它渲染页面。**但登录这一层
不能省**：租户条件靠当前会话补，不挂的话这个端点回的是所有租户的字典。

其余接口各卡一个权限码（`DictPerm`），取值逐字对齐 RuoYi 的
`@SaCheckPermission("system:dict:*")`；字典类型和字典数据共用同一批码，RuoYi 就是这么挂的。
`/type/optionselect` 跟着 `list` 走，RuoYi 那条没挂任何权限——它是字典管理页选类型用的，和列表页
在同一道门后面，两条口径不一样反而奇怪。`/type/refreshCache` 卡的是 `remove` 不是 `edit`，
也跟着 RuoYi。

## 业务规则在哪

都在 `service.py`，五条：

- **字典类型在租户内唯一。** 数据库上还有一条 `(tenant_id, dict_type)` 唯一约束兜底：并发的两个
  新增都能通过用例里的查重，只有数据库拦得住。
- **同一个类型下键值不能重复。** 键值是前端匹配标签的依据，重复之后同一个值会渲染出两种文案，
  取到哪一种看查询顺序。
- **字典类型改名要把数据行上的 `dict_type` 一起改**（同一个事务里）。漏了这一步，原来的字典数据
  会连同类型一起从前端消失——行还在库里，但再没有类型能匹配到它们。
- **类型下还有数据时不让删**，和 RuoYi 一致：连着删会留下一批谁也查不到的孤儿行。
- **批量删除里出现库里没有的 id 时抛 404，整批都不删。** RuoYi 那边是静默跳过，但批量删是从列表
  页勾出来的，勾中的行已经不在库里说明这一页数据过期了，静默成功会让操作者以为删掉了别的东西。

`dictType` 的命名格式（字母开头，只能小写字母、数字、下划线）卡在请求体上，和 RuoYi 的
`RegexConstants.DICTIONARY_TYPE` 一致。列表接口不卡：按半截类型名筛是正常用法。

## 缓存这条线

`/data/type/{dictType}` 走 redis，key 是 `dict:{dictType}`，对应 RuoYi 的 `CacheNames.SYS_DICT`。
前端每开一个页面就要按类型取几次字典，这是本模块最热的读。

- **查不到的类型也缓存成空列表。** 不缓存的话，前端一个写错的类型名会让每次渲染都打一次注定不
  命中的查询——这是缓存穿透最常见的来源。
- **每条写入路径都自己失效**：改类型名删新旧两个 key，把一条数据挪到别的类型下也删两个。
- key 不带 `global:` 前缀，多租户部署下自动按租户隔离：各租户的字典内容不一样，共用一个 key 会让
  A 租户看到 B 租户配的选项。
- 还有一个 12 小时的兜底 TTL（`CACHE_TTL`），只在失效漏掉时起作用（比如进程在提交之后、失效之前
  被杀）。
- `DELETE /type/refreshCache` 清掉本租户的全部字典缓存。正常路径下用不到，是直接改库之后的兜底
  开关。只清本租户：key 带着租户前缀，一个租户的管理员没道理清掉别人的。

## 初始字典和后端枚举的对应关系

初始数据照搬 RuoYi，主键的空档（类型缺 4/5，数据缺 8~11）也照搬——补齐会让两边的库对不上。几个
类型的取值和本项目的代码是绑在一起的，改字典数据前先看这一栏：

| 字典类型 | 对应代码里的什么 |
| --- | --- |
| `sys_normal_disable` | `app/shared/enums.py` 的 `Status` |
| `sys_notice_type` / `sys_notice_status` | `modules/notice/constants.py` 的两个枚举 |
| `sys_oper_type` | `modules/operlog/constants.py` 的 `BUSINESS_TYPE_CODES`（落库的整数） |
| `sys_common_status` | 登录日志的 `status`（0 成功 1 失败） |
| `sys_grant_type` | `modules/auth/constants.py` 的 `GrantType` |
| `sys_device_type` | `sys_client.device_type` |

`sys_oper_type` 里的 `8`（生成代码）本项目不产：没有代码生成器，`BUSINESS_TYPE_CODES` 直接跳到
9。留着这一条是为了接管 RuoYi 的存量日志时那一列照样翻译得出来。

`sys_grant_type` 比本服务实现的多两条（`xcx`、`social`）：那两种登录方式还没做，字典里留着不影响
——登录时是 `GrantType` 说了算，字典只管前端怎么显示。

## 和 RuoYi 的差异

- **字典数据必须挂在建过的类型下。** RuoYi 不校验，`dictType` 打错一个字母照样存得进去，然后那条
  数据谁也查不到：前端按类型取匹配不上，字典管理页按类型筛也筛不出来，只有直接翻库才发现得了。
- **`sys_dict_data` 上加了 `(tenant_id, dict_type)` 索引。** RuoYi 那张表没有，而"按类型取字典"
  是前端每开一个页面就要打几次的查询，没索引就是全表扫。
- **`dictSort` 必填。** RuoYi 的 Bo 允许它为空，那一列又 not null，漏传要等到 INSERT 才炸成一个
  500；前端的字典表单本来就带着这个输入框。
- **字典数据列表不收时间范围。** RuoYi 的 `buildQueryWrapper` 没有拼它，收一个不往 where 里放的
  参数，等于让前端以为筛得动。字典类型列表照常支持（RuoYi 那边拼了）。

## 导出

两条 `/export` 都是 POST，回的是 xlsx 文件流（本模块仅有的不走 `R` 信封的接口），一页一页取一页
一页写，整张表不进内存。

**收的是 `*FilterQuery` 而不是 `*ListQuery`**：筛选项和排序和对应的 `/list` 完全一样，但不收
`current` / `size`。导出的是筛选条件命中的全部数据，分页参数收下来不生效，画在 Swagger 上只会让
前端以为能只导某一页。旧前端照旧带着分页参数也不会 422，多余的查询参数直接忽略。

表头沿用 RuoYi 那两个 Vo 上的 `@ExcelProperty`。`cssClass` 和 `listClass` 不导出，RuoYi 那边也
没标——它们是给前端渲染用的样式名，导出文件是给人看的。

"是否默认"那一列导的是文案不是 `Y` / `N`，文案查 `sys_yes_no` 字典（对应 RuoYi 的
`@ExcelDictFormat`），所以字典在导出自己的时候顺带用了自己那份缓存。字典里没配这一项时回落到
原始值，一个还没配字典的部署照样导得出东西。

## 已知缺口

- **没有导入接口。** RuoYi 也没有（那两个 Controller 只有 `/export`）。字典数据要批量灌的话，
  走迁移比走导入靠谱：它是配置数据，该跟着版本走。
- **没有数据权限过滤。** 本项目的自动拼接只做了租户隔离，所以进得来的人看得见本租户全部字典。
- **改字典类型名不是幂等的。** 中途失败会回滚，但两张表的改动落在一个事务里靠的是同一个会话——
  换成分库分表之后要重新想。
- **`getDictLabel` / `getDictValue` 那套翻译方法没迁。** RuoYi 用它在导出 Excel 时把码翻成中文，
  本项目还没有导出。要的时候加在 `DictDataService` 上，`data_of_type` 已经是它需要的全部。
- 公告推送里的类型名仍写死在 `modules/notice/constants.py`，没改成查字典：为一句推送文案让公告的
  写入路径挂上字典模块和一次 redis 读，不划算。
