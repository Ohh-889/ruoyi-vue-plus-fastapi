# skroc-fast

基于 FastAPI 和 uv 的 Python API 项目。

## 环境要求

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)

## 本地运行

```bash
uv sync
uv run uvicorn app.main:app --reload
```

服务启动后可访问：

- API v1: http://127.0.0.1:8000/api/v1/
- Swagger: http://127.0.0.1:8000/docs
- 健康检查: http://127.0.0.1:8000/api/v1/health

## 目录结构

接口按版本划分，新增版本时在 `app/api/` 下新建 `v2/`，并在 `app/api/router.py` 中挂载即可，v1 保持不变。

```
app/
├── main.py                    # 应用入口，挂载 API_PREFIX
├── config.py                  # 配置（含 api_prefix，默认 /api）
├── core/
│   ├── redis.py               # key 自动加前缀的 redis 客户端
│   └── operlog/               # 操作日志
└── api/
    ├── router.py              # 汇总各版本路由
    └── v1/
        ├── router.py          # 汇总 v1 各模块路由
        └── endpoints/
            ├── general.py     # GET /api/v1/
            └── health.py      # GET /api/v1/health

tests/
├── conftest.py                # client / v1_prefix fixture
└── api/v1/                    # 与接口目录一一对应
```

## 操作日志

给会改变状态的接口自动记录"谁在什么时候干了什么"：操作人、IP、入参、返回值、耗时、异常。

```python
from fastapi import APIRouter

from app.core.operlog import BusinessType, OperLogRoute, oper_log

router = APIRouter(route_class=OperLogRoute)


@router.post("/users")
@oper_log("用户管理", business_type=BusinessType.INSERT, exclude_params=["nickname"])
async def create_user(payload: UserCreate) -> UserOut: ...
```

两个必须做的动作：router 声明 `route_class=OperLogRoute`，接口标 `@oper_log`。
**`route_class` 不会从父路由继承**，每个定义 endpoint 的 router 都要自己声明。

约定与注意事项：

- **只标增删改、导入导出、授权**。查询接口标了会让日志表几天就撑爆，且没有审计价值。
- `password` / `token` / `secret` 一类字段按子串自动脱敏，业务字段用 `exclude_params` 补充。
- 只记录能解析成键值对的 body（JSON、表单）。文件上传和超过 64KB 的 body 直接跳过——认不出
  结构就没法按 key 脱敏，宁可不记也不能原样落库。
- 单字段超过 3800 字符会截断；返回值太大的接口建议加 `save_response=False`。
- 日志写入是后台协程批量做的，不阻塞请求；队列满了丢日志并告警，不会拖垮业务。
- 默认输出结构化 JSON 到 `app.operlog` logger。接数据库后实现一个 `LogSink` 替换即可，
  采集层不用改。

`OPER_LOG_TRUST_PROXY` 控制是否从 `X-Forwarded-For` 取 IP。该头客户端可伪造，只有确认前面
挂了会覆写它的可信代理时才开——审计日志里一个能被伪造的 IP 比没有 IP 更糟。

## 开发检查

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

环境变量可参考 `.env.example`，复制为 `.env` 后按需修改。
