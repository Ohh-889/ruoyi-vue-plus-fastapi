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
- **大文件怎么走**：`prepare_upload` + `confirm_upload`，见下面"前端直传"。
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

## 前端直传（大文件）

小文件走 `POST /resource/oss/upload` 一次搞定；超过 `OSS_MAX_UPLOAD_SIZE`（默认 `50MiB`）的
走直传，字节直接进桶不流过本进程，上限由 `OSS_DIRECT_UPLOAD_MAX_SIZE`（默认 `2GiB`）卡。

```
① POST /resource/oss/presign   { originalName, contentType, size }
   → { token, url, fields, maxBytes, expiresIn }
② 前端 POST 到 url             fields 原样塞进 FormData，file 放最后一个，不要带 Authorization
③ POST /resource/oss/confirm   { token }  → 登记记录，返回和 upload 一样的 OssUploadResponse
```

四件事必须知道：

- **对象 key 由后端生成，确认只认 token。** `fields.key` 前端看得见（POST Policy 要求把它当
  表单字段发出去），但改了签名就废。确认接口不收 key —— 收了就等于让调用方指定登记哪个对象，
  包括别人已经传好的。这是整套方案唯一的安全边界。
- **大小由桶强制，不是后端。** 用 POST Policy 而不是预签名 PUT，就为了 `content-length-range`
  这一条。超限的请求桶直接回 `EntityTooLarge`，后端连知道都不用知道。签发时那个 `size` 只是
  提前挡一道，让用户不用传完才知道不行。
- **必须在桶上配 CORS。** 浏览器直接 POST 到桶是跨域请求，桶要允许来源、允许 POST、允许
  `Content-Type` 头。MinIO 默认放开（`MINIO_API_CORS_ALLOW_ORIGIN=*`），云厂商要去控制台配。
  不配的表现是前端一个字节都传不上去，而后端毫无日志 —— 因为请求根本没到后端。
- **确认时以桶为准。** `confirm` 会 `head_object` 一次，桶里没有就不登记（回 400），大小和
  类型取桶报的实际值。所以直传登记的 `fileSize` 比中转那条路更可信 —— 中转记的是客户端报的。

## 已知的临时实现和缺口

- **直传的孤儿对象没人收。** 签了凭证、传上去了、但没调 `confirm`（关页面、断网），桶里就留下
  一个没有记录引用的对象，一直占空间。待确认记录只在 redis 里躺一小时就过期了，之后连"有过
  这么个 key"都查不到。运维侧的办法是给桶配生命周期规则；代码侧要做得先给未确认对象一个可
  识别的前缀或标签，本版没做。
- **单次直传上限 5GiB**，是 S3 单次 POST 的协议上限。再大要接分片上传（前端分块、后端签每一段
  再合并），两边都没做。
- **上传下载的中转那条路仍然占 worker。** 50MB 的文件在 10Mbps 上行下要占住一个 worker 八十秒。
  前端应该按文件大小自动选路，别让所有上传都走中转。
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
