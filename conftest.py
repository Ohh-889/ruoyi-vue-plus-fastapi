"""在导入应用之前把测试需要的环境变量灌好。

`/auth/login` 标了 `@api_encrypt`，而路由是在 import app 的那一刻构造的，那时读不到密钥
应用直接起不来。pytest 先加载根目录的 conftest，再加载 `tests/conftest.py` 里的
`from app.main import app`，所以这件事只能放在这里做。
"""

import os

from tests.crypto_keys import app_key_pair

# 直接赋值不用 setdefault：本地 .env 里配的密钥不该影响测试结果
os.environ["API_CRYPTO_PRIVATE_KEY"] = app_key_pair().private_pem.replace("\n", "\\n")

# 通知模块的后台协程在测试里一律关掉，理由同上：本地 .env 不该影响测试结果。
#
# 打开它的话，session 级的 client fixture 跑 lifespan 时会去真的连 Redis（租雪花机器号）
# 并起 relay 协程，而 relay 每秒轮询真 MySQL —— 测试于是依赖两个外部服务，
# 而且那个常驻协程会让测试进程迟迟不退出。
#
# 通知模块自己的用例不走 lifespan：它们直接构造 service，雪花发号器由
# tests/modules/notification/conftest.py 塞一个固定机器号的假实现。
os.environ["NOTIFY_ENABLED"] = "false"
# 共用的 TestClient 在用例级 fakeredis 生效之前启动。实时传输各自用独立测试应用。
os.environ["WEBSOCKET_ENABLED"] = "false"
os.environ["SSE_ENABLED"] = "false"
