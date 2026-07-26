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

## 开发检查

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

环境变量可参考 `.env.example`，复制为 `.env` 后按需修改。
