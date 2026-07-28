"""密码哈希。

用 bcrypt 是为了兼容 RuoYi 存量数据：hutool 写出来的 $2a$ 哈希 pyca/bcrypt 校验得了，
用户不用改密码。换 argon2id 就得让所有人先重设一次。

新哈希写出来是 $2b$。Java 端能不能反过来校验没验证过。
"""

from __future__ import annotations

from functools import lru_cache

import bcrypt

from app.config import get_settings

# bcrypt 只看前 72 字节。pyca/bcrypt 5.0 起超长直接抛 ValueError，不再静默截断，
# 不拦的话 25 个汉字的密码会让注册接口 500。
MAX_PASSWORD_BYTES = 72

# 算假哈希用的明文，值本身不重要，只是要有一次真实开销。
_DUMMY_PASSWORD = "skroc-fast"


class PasswordTooLong(Exception):
    """密码超过 bcrypt 能处理的长度。

    正常该由接口层的 schema 按字节数拦下来。这里是兜底，免得漏了哪个入口就写出一个存得
    进去却永远登不进来的账号。
    """


def hash_password(plain: str) -> str:
    """明文 → 哈希串。盐由 bcrypt 生成并写进结果，不用另存一列。"""
    encoded = plain.encode()
    if len(encoded) > MAX_PASSWORD_BYTES:
        raise PasswordTooLong(f"密码 {len(encoded)} 字节，超过 {MAX_PASSWORD_BYTES} 字节上限")
    return bcrypt.hashpw(
        encoded, bcrypt.gensalt(rounds=get_settings().password_bcrypt_rounds)
    ).decode()


def verify_password(plain: str, hashed: str) -> bool:
    """校验明文是否匹配库里的哈希，对不上的一切情况都返回 False。

    哈希串为空或格式不对也返回 False。password 列默认是空串，从没设过密码的账号来登录，
    该得到的是"密码错误"，不是 500（bcrypt 对空盐抛 ValueError）。
    """
    encoded = plain.encode()
    if len(encoded) > MAX_PASSWORD_BYTES:
        return False
    try:
        return bcrypt.checkpw(encoded, hashed.encode())
    except ValueError:
        return False


def dummy_verify() -> None:
    """账号不存在时也走一次校验，把响应时间拉平。

    不走的话"查无此人"是一毫秒、"密码错了"是几百毫秒，掐表就能把注册过的账号筛出来。
    """
    verify_password(_DUMMY_PASSWORD, _dummy_hash())


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    """真算一次。轮数可配，写死的哈希和线上配置对不上，时间就拉不平了。"""
    return hash_password(_DUMMY_PASSWORD)
