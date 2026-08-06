# cache

缓存监控上下文。对应 RuoYi 的 `CacheController.getInfo()`。

读的是 **redis 服务端自己的运行统计**，不是业务数据：版本、内存、客户端数、key 总数、每个命令
被调了多少次。管理端的"缓存监控"页面就靠这一条接口。

## 对外入口

`service.py` 的 `CacheMonitorService.overview()`，返回 `CacheOverview`。目前只有接口层调它。

| 接口 | 说明 |
| --- | --- |
| `GET /monitor/cache` | redis 运行信息 + key 总数 + 命令统计 |

响应字段沿用 RuoYi 的 `CacheListInfoVo`：`info` / `dbSize` / `commandStats`，迁过来的前端不用改。

## 没有 repository

这个模块没有自己的 key，也不写任何东西，`service.py` 直接拿 redis 客户端发 `INFO` / `DBSIZE`。
建一个只转发三条命令的 `repository.py` 不会让谁更好读。

## info 的值为什么都是字符串

redis-py 解析 `INFO` 时会顺手把数字转成 `int` / `float`，把 `keys=1,expires=0` 这种行转成嵌套
dict。前端写的是 `info.aof_enabled === '0'`（全等比较），收到数字 `0` 会显示成"AOF 已开启"。
所以 `service.py` 把每个值还原成 INFO 里的那一行文本再端出去，嵌套的那种拼回 `k=v,k=v`。

字段也不做挑选：redis 版本之间 INFO 会多几行少几行，挑一遍等于每升一次 redis 就要回来改一次。

## dbSize 是整个库的 key 数

`DBSIZE` 数的是当前 redis 库里的全部 key，包含别的项目的前缀、别的租户的那一段。这和 RuoYi
一致，也是这个数该有的含义 —— 它回答的是"这个 redis 存了多少东西"，不是"我这个租户存了多少"。
要按前缀数只能 `SCAN` 全量扫，一个监控页面不值得。

同理，`commandStats` 统计的是整个 redis 实例自启动以来的调用次数，多个应用共用一个 redis 时，
饼图里有别人打的命令。

## redis 挂了会怎样

不接管，交给 `core/exceptions.py` 里已有的那几条 redis 映射：连不上和超时是 503 带
`Retry-After`（重试有用），其余 `RedisError` 是 500（多半是代码写错了，重试没用）。所以本模块
没有 `exceptions.py`。

## 已知缺口

- **只有超管能看。** 权限点模块还没接，先用 `SuperAdminDep` 代管，对应 RuoYi 的
  `monitor:cache:list`。接上之后把这一个依赖换成权限校验，端点一行不用动。
- **plus-ui 上那几条缓存管理接口没有实现。** `getNames` / `getKeys` / `getValue` /
  `clearCacheName` / `clearCacheKey` / `clearCacheAll` 在 RuoYi-Vue-Plus 的后端已经删掉了
  （能从浏览器读任意 key 的值、清空整个 redis），本项目不打算加回来。
- **测试里没有真实 redis 的那一段。** fakeredis 不实现 `INFO`，所以 `test_service.py` 用的是
  一个只回放固定 INFO 文本的替身，`test_router.py` 换掉整个 service。真实 redis 上的行为要靠
  手工验一次。
