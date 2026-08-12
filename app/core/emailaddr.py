"""邮箱地址的规范化。

user 收邮箱、auth 拿邮箱查账号和发验证码，两边必须用同一份规则。各写一份的话，只要有一处
不一致，症状就是"改得进去、登录查不到"，而且只在某些大小写组合上复现。
"""

from __future__ import annotations


def normalize_email(value: object) -> object:
    """去首尾空白、转小写，空串当没填。不是字符串就原样退回，类型错留给校验器去报。

    收邮箱的请求字段都要挂上它，写成 `field_validator("email", mode="before")` 的实参。

    转小写不是为了整齐。MySQL 默认的 utf8mb4_general_ci 让唯一索引和等值查询都不区分大小写，
    PostgreSQL 两样都区分：不统一落库的话，同一份代码换个库就多出一批唯一索引拦不住的重复
    账号，而登录按等值查只能命中其中一个。
    """
    if not isinstance(value, str):
        return value
    return value.strip().lower() or None
