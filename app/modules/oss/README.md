# oss（对象存储）

文件的上传、下载、删除，以及"连哪个桶"那份配置的增删改查。对应 RuoYi 的 `SysOssController`
和 `SysOssConfigController`，两张表 `sys_oss` / `sys_oss_config`。

## 对外能力

HTTP 接口两组，前缀分别是 `/resource/oss` 和 `/resource/oss/config`，权限点也是分开的两套
（`system:oss:*` 和 `system:ossConfig:*`）。**配置那组管的是 AccessKey 和 SecretKey，别跟文件
那组一起发给同一个角色。**

模块内的用例入口是 `service.py` 的 `OssService` 和 `OssConfigService`。目前没有别的模块调用
oss，所以没有模块根 `dependencies.py` —— 哪天用户头像、公告附件要拿文件，把 `api/deps.py`
里的装配整个搬到 `dependencies.py` 就行。

## 业务规则在哪

- **一次上传怎么走**：`OssService.upload`。先挑默认配置 → 生成对象 key → 传桶 → 写库。
  顺序不能反，理由写在方法上。
- **文件回到哪个桶**：`storage.py` 的 `OssStorageResolver`。上传用默认配置，下载和删除用
  文件记录里的 `service` 那条 —— 默认配置后来改了不影响历史文件。
- **私有桶的外链**：`OssService._with_access_url`。私有桶每次现签一条 120 秒的临时地址，
  所以 `url` 不能被前端缓存。
- **对象 key 长什么样**：`keys.py`。`前缀/租户/年/月/日/uuid.后缀`，写进库之后就不能变了。
- **哪条配置是默认**：`sys_oss_config.status`，取值反直觉 —— **0 才是"是"**（RuoYi 口径）。
  切换默认走 `mark_default`，先全置成非默认再置一条，同一个事务。

配置存数据库而不是环境变量，是为了能在后台页面上改、能按租户各配各的桶。客户端本身的创建和
复用在 `app/infra/oss/`，那一层不认识数据库也不认识租户。

## 缓存

存储配置进 redis（`cache.py`），命名空间 `oss:config`，不带 `global:` 前缀所以自动按租户
隔离。**AccessKey 和 SecretKey 明文进缓存**（RuoYi 也是），redis 的访问权限因此等同于对象
存储的访问权限。

RuoYi 是启动时把整张表灌进缓存，这里改成读时回填：启动顺序里少一个"数据库必须先连上"的
依赖，新加的租户也不用重启就生效。

## 已知的临时实现和缺口

- **上传下载都走服务器中转。** 文件流过本进程，带宽和 worker 占用都算在服务端头上。上限由
  `OSS_MAX_UPLOAD_MB` 卡（默认 50MB），再大就该接前端直传：后端签一条预签名 PUT，前端直接
  传到桶，回来登记一条记录。设施层的 `presigned_get_url` 已经在了，直传要补的是
  `presigned_put_url` 和一个登记接口。
- **列表页逐行签临时地址。** 私有桶下，一页 10 条就签 10 次。签名是本地计算不发请求，但
  `_with_access_url` 里每行都会走一次 `resolver.of()`；同一页多半是同一套配置，命中的是
  redis 缓存，没有做进程内的短期记忆。
- **响应里没有 `secretKey`。** 和 RuoYi 不一样，那边原样返回。代价是前端改配置时必须重填
  一遍密钥。
- **上传人姓名是用例补的，不是序列化时翻译的。** RuoYi 靠 `SysOssVo.createByName` 上的
  `@Translation` 在写 JSON 时逐行查库（一页 10 条就是 10 次单行查询）。这边 `_views()` 一次
  把整页的 id 交给 `UserService.usernames_of`，一条 `IN` 查询。查不到的人留空串。
  `open_download` 那条不查，下载响应用不到这一列。
- **`ext1` 是没有结构约束的 JSON 字符串**，沿用 RuoYi 的 `SysOssExt` 字段名，目前只写
  `fileSize` 和 `contentType`。写它的只有 `service.py` 的 `_ext1` 一处。
- **删除是先删桶再删库。** 中间失败会留下"对象已删、记录还在"的行，点开是 404。重新删一次
  能收干净 —— S3 删不存在的 key 返回成功。
- **没有秒传和去重**：同一个文件传两次就是两个对象两条记录。RuoYi 的 `SysOssExt` 里留了
  `md5` 字段，但两边都没实现。
- **桶不会自动创建**，也不设桶策略。桶由运维预先建好，和 RuoYi 一致。
