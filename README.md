# skroc-fast

基于 FastAPI 的多租户后台，面向需要用户、部门、角色、菜单和数据权限的管理系统。
本项目是 RuoYi-Vue-Plus v5 的 Python 后端实现，包含数据库迁移和部署配置，前端需另行接入。

**v0.1.0 预览版 · [MIT](LICENSE) · 停止维护**

Python 版已停止维护，后续不再发布版本更新或安全补丁，也不再响应问题。
从 RuoYi-Vue-Plus 6.0 起，本项目将改用 TypeScript，计划用同一种语言开发前端、后端和 Agent。

欢迎 Fork 后自行维护。用于真实业务前，请自行审查代码、更新依赖并验证部署环境。

[快速启动](#快速启动) · [已有部署升级](#已有部署升级) · [开发与部署参考](docs/reference.md) · [架构决策](docs/architecture.md) · [第三方声明](THIRD_PARTY_NOTICES.md)

## 快速启动

在项目根目录运行，需要 [uv](https://docs.astral.sh/uv/) 和 Python 3.12+。首次启动先生成本地配置。

```bash
uv sync --locked
uv run python -m scripts.init_env
```

脚本按照 [.env.example](.env.example) 创建 `.env`，为请求加密、MySQL 和 MinIO 生成独立凭据。
已有 `.env` 时跳过第二步，脚本拒绝覆盖。请勿提交或分享生成的文件。

### 只看 API 文档

```bash
uv run uvicorn app.main:app --reload
```

打开 [Swagger UI](http://127.0.0.1:8000/docs) 或访问 [健康检查](http://127.0.0.1:8000/api/v1/health)。
这两项无需启动 MySQL 和 Redis。健康检查只反映进程是否存活，登录和业务接口还需要下方的服务。

### 使用 Docker Compose 运行后台

安装 Docker 和 Compose v2，使用上面生成的 `.env`。镜像默认构建为 Linux amd64。

```bash
docker compose up -d --build --wait api nginx
docker compose exec api python -m scripts.init_admin
curl -fsS http://127.0.0.1:8080/api/v1/health
```

Compose 会启动 MySQL、Redis，执行迁移，再启动 API 和 Nginx。首次激活时按提示输入两次独立密码。
[Swagger UI](http://127.0.0.1:8080/docs) 通过本机 8080 端口访问。根路径留给前端的 `dist/`，
没有打包前端时请直接访问 `/docs`。停用本地服务可用 `docker compose stop`。

### 使用自己的 MySQL 和 Redis

用 MySQL 8 创建空库，字符集选 `utf8mb4`。在 `.env` 中配置 `DATABASE_URL` 和 `REDIS_URL`，
确认账号、密码和库名指向新建的开发环境，然后运行以下命令。

```bash
uv run alembic upgrade head
uv run python -m scripts.init_admin
uv run uvicorn app.main:app --reload
```

### 首次登录

- 默认租户为 `000000`，管理员为 `admin`，没有通用初始密码。初始化命令只可激活一次，
  密码长度为 15 至 20 个字符，上限为 72 个 UTF-8 字节。
- 登录请求必须加密。使用 `uv run python -m scripts.init_env --public-key` 导出客户端公钥。
  仅将公钥交给客户端。Swagger 中的登录示例展示加密前的字段，直接发送明文会被拒绝。
- 先请求 `GET /api/v1/auth/code` 获取图形验证码。使用 [登录契约](docs/reference.md#登录)
  中的字段和预置 PC 客户端标识，按[加密协议](docs/reference.md#接口传输加解密)提交请求。
  Python 示例见 [post_encrypted](tests/encrypted_client.py)，实际接入时换用上一步导出的公钥。

## 功能与边界

| 能力 | 入口与注意事项 |
| --- | --- |
| 租户与权限 | [租户开通](app/modules/tenant/README.md)、[角色与数据范围](app/modules/permission/README.md)、[用户管理](app/modules/user/README.md) |
| 认证与审计 | [登录与会话](app/modules/auth/README.md)、[操作日志](app/modules/operlog/README.md)、[登录日志](app/modules/logininfor/README.md) |
| 实时与通知 | [WebSocket 和 SSE](app/infra/realtime/README.md)、[通知收件箱和邮件投递](app/modules/notification/README.md)默认关闭。启用通知需额外启动 worker，发信需配置 SMTP |
| 文件与导入 | [对象存储](app/modules/oss/README.md)、[Excel 导入导出](docs/reference.md#excel-导入导出)。上传需要配置存储桶和访问权限 |
| 订单 | [领域建模示例](app/modules/order/README.md)，使用带过期时间的 Redis 仓储，仅供参考 |

新配置仅将 Nginx 和 MinIO 暴露到回环地址。短信默认写入日志，HTTP 跨域策略默认宽松。
对外提供服务前请配置 HTTPS、限制来源、禁用或替换日志短信通道，且不要运行演示数据脚本。
更多配置见[部署参考](docs/reference.md#容器部署)。

## 已有部署升级

1. 备份数据库，暂停旧版 API 和 worker，核对管理员恢复途径。迁移会停用仍使用历史预置密码的账号，
   解绑预置管理员的示例邮箱和手机号，清空系统内置的默认导入密码。自定义值保留，降级不会恢复旧凭据。
2. 检查 `USER_IMPORT_DEFAULT_PASSWORD` 和各租户的 `sys.user.initPassword`，避免继续共享初始密码。
   执行 `uv run alembic upgrade head`。仍使用旧预置密码的启用管理员需要运行一次 `scripts.init_admin`，
   已改密或手工停用的账号不能用它重置。
3. **数据库迁移不会撤销已签发的 Redis 会话。** 恢复对外访问前，请在受控环境通过在线会话管理
   使受影响的历史会话下线。启用通知前检查待发和失败的历史邮件，恢复调度后到期记录会继续投递。
4. 复核反向代理配置。新版 Nginx 默认关闭演示方法限制，并代理 `/docs` 和 `/openapi.json`。
   旧配置缺少 `PUBLISH_HOST` 时保留原来的监听范围，按需设为 `127.0.0.1`。

## 本地检查

```bash
uv run pytest -q
uv run ruff check app tests scripts
uv run ruff format --check .
uv run lint-imports
uv run mypy app
```

测试默认使用 SQLite 和 fakeredis。连接已完成迁移的独立 MySQL 开发库后，可执行
`uv run alembic check` 检查模型与表结构差异。

## 许可

原创代码按 [MIT 许可证](LICENSE) 发布。分发时保留版权和许可声明，并查看
[第三方声明](THIRD_PARTY_NOTICES.md) 中列出的 RuoYi、RuoYi-Vue-Plus 和 ip2region 来源与许可。
