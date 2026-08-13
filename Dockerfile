# syntax=docker/dockerfile:1

# 构建和运行分两个阶段。编译器、uv、下载缓存都留在 builder 里，最终镜像只有 venv 和源码。
# API、后台 worker、数据库迁移用的是同一个镜像，差别只在 command，见 docker-compose.yml。

FROM python:3.12-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.11.6 /uv /usr/local/bin/uv

# asyncmy 在 PyPI 上只发了 x86_64 的 manylinux wheel，aarch64 得从 sdist 现编。构 arm 镜像时
# 缺编译器会在 uv sync 那一步失败，报错指向 Cython，看不出是这里少装了东西。
RUN apt-get update \
 && apt-get install -y --no-install-recommends gcc \
 && rm -rf /var/lib/apt/lists/*

# 基础镜像自带 3.12，不让 uv 再下一份解释器。link-mode 要 copy：venv 整个拷进下一阶段，
# 硬链接指向的 uv 缓存目录不会跟着过去。
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# 先只拷锁文件装依赖，改业务代码时这一层命中缓存。--no-dev 把 pytest / mypy / fakeredis 挡在
# 镜像外；--no-install-project 是因为项目自己不进 venv，靠 PYTHONPATH 引 —— 装进去的话
# site-packages 里会多一份 app/，那 11MB 的 ip2region 地址库要占两遍。
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project


FROM python:3.12-slim

# slim 不带时区库，只设 TZ 是不生效的。设错的后果是登录日志、操作日志的时间戳差 8 小时，
# 而且只在容器里复现。多节点部署时各节点必须一致。
RUN apt-get update \
 && apt-get install -y --no-install-recommends tzdata \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 app
ENV TZ=Asia/Shanghai

# venv 里的可执行文件写死了绝对路径，这里的 WORKDIR 必须和 builder 完全一致，
# 否则 uvicorn 一启动就报找不到解释器。
WORKDIR /app

COPY --from=builder /app/.venv ./.venv
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./

# 导出用的临时目录。容器的 /tmp 常常是很小的 tmpfs，十万行的导出会把它撑爆。
# 先建好并给到 app 用户，compose 把卷挂在这里时才会继承这个属主。
RUN install -d -o app -g app /var/tmp/skroc

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH=/app \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

USER app
EXPOSE 8000

# 只判进程还活着。这个端点不碰数据库和 Redis，库挂了它照样返回 ok，不能拿它当 readiness。
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=2)"

# --no-proxy-headers 关掉 uvicorn 自带的那一层。它默认开着，会按 X-Forwarded-For 覆写
# request.client.host，只是默认只信 127.0.0.1 所以碰巧没生效。一旦有人放开
# FORWARDED_ALLOW_IPS，TRUST_PROXY=false 的部署也会拿到可伪造的 IP，按 IP 的限流跟着失效。
# 取客户端 IP 只该有 TRUST_PROXY 一个开关。
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]
