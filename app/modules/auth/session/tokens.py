"""令牌串和设备标识怎么生成、怎么变成 redis 里的那一份。

存进 redis 的是令牌的 sha256，不是令牌本身。redis 的 dump、慢查询日志、误开的监控面板都
可能把 key 露出去，露出去的如果是令牌原文，看到的人直接就登进来了。摘要不加盐也不用慢
哈希：令牌是 32 字节随机串，没有字典可以拿来撞。

`sid` 是第三样东西：一次登录（也就是一台设备）的标识。它和令牌分开，因为令牌每次续签都换，
而"这是我手机上那次登录"必须跨续签保持同一个值——在线设备列表里的每一行认的就是它。
"""

from __future__ import annotations

import hashlib
import secrets

# 32 字节即 256 位熵，urlsafe 编码后是 43 个字符。
TOKEN_BYTES = 32
# sid 比令牌短：它不是凭据，拿到别人的 sid 也做不了什么（踢人只在自己的在线索引里找）。
SID_BYTES = 24


def new_token() -> str:
    """签发一个新令牌。用 secrets 不是 random，后者的输出可以由几个样本反推。"""
    return secrets.token_urlsafe(TOKEN_BYTES)


def new_sid() -> str:
    """开一次新登录。续签时不调它，沿用旧的 sid。"""
    return secrets.token_urlsafe(SID_BYTES)


def digest(token: str) -> str:
    """令牌 → 存进 redis 的那一份。"""
    return hashlib.sha256(token.encode()).hexdigest()
