"""在导入应用之前把接口传输加密的私钥灌进环境变量。

`/auth/login` 标了 `@api_encrypt`，而路由是在 import app 的那一刻构造的，那时读不到密钥
应用直接起不来。pytest 先加载根目录的 conftest，再加载 `tests/conftest.py` 里的
`from app.main import app`，所以这件事只能放在这里做。
"""

import os

from tests.crypto_keys import app_key_pair

# 直接赋值不用 setdefault：本地 .env 里配的密钥不该影响测试结果
os.environ["API_CRYPTO_PRIVATE_KEY"] = app_key_pair().private_pem.replace("\n", "\\n")
