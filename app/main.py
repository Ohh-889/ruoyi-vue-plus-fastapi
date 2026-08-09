"""ASGI 入口：uvicorn / gunicorn 找的就是这里的 `app`。

装配的全部内容在 `app/bootstrap.py`，运行期资源的启停在 `app/lifecycle.py`。这里只留一个
模块级实例，因为部署和测试都按 `app.main:app` 这个名字拿它。
"""

from __future__ import annotations

from app.bootstrap import create_app

app = create_app()
