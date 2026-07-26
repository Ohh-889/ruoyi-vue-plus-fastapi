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

- API: http://127.0.0.1:8000
- Swagger: http://127.0.0.1:8000/docs
- 健康检查: http://127.0.0.1:8000/health

## 开发检查

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

环境变量可参考 `.env.example`，复制为 `.env` 后按需修改。
