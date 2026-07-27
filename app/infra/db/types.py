"""加密列类型：在模型上声明一次，读写自动加解密。

RuoYi 那边这件事要一个扫包的 EncryptorManager 加两个 MyBatis 拦截器，靠反射改传入对象和
结果对象的字段。SQLAlchemy 的 TypeDecorator 直接长在列定义上，不需要扫包、不需要反射，
也不会因为 typeAliasesPackage 写错就静默不加密。

    class SysUser(Base):
        phone: Mapped[str] = mapped_column(EncryptedStr(256))
        phone_index: Mapped[str] = mapped_column(BlindIndex("phone"), index=True)

业务代码只赋 `phone`，索引列由 `register_blind_index_sync()` 装的监听器跟着走。落库时一列
变密文、一列变 HMAC；查询用 `where(SysUser.phone_index == "13800138000")`，比较值会走同一个
HMAC，所以对得上。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Dialect, String, event, inspect
from sqlalchemy.orm import Session
from sqlalchemy.types import TypeDecorator

from app.core.fieldcrypt import (
    FieldCryptError,
    blind_index,
    decrypt,
    encrypt,
    get_keyring,
    is_encrypted,
)


class PlaintextInEncryptedColumn(FieldCryptError):
    """加密列里读到了没加密的值。

    要么是加密之前的存量数据，要么是有人绕过 ORM 直接写了库。默认当错误处理：
    静默返回明文的话，加密链路整个坏掉都不会有人发现。
    """


class EncryptedStr(TypeDecorator[str]):
    """存密文、取明文的字符串列。

    length 要按密文算，不是按明文：密文是 `enc:v1:<密钥id>:` 加上 base64，长度大约是
    明文字节数的 4/3 再加 60。存 11 位手机号给 128 够用，存 200 字的地址给 512。
    留小了数据库会静默截断，然后这列就再也解不开了。
    """

    impl = String
    cache_ok = True

    def __init__(self, length: int | None = None, *, allow_plaintext_reads: bool = False) -> None:
        """allow_plaintext_reads 只在把存量明文迁成密文的过程中打开，迁完就关掉。"""
        super().__init__(length)
        self.allow_plaintext_reads = allow_plaintext_reads

    def process_bind_param(self, value: str | None, dialect: Dialect) -> str | None:
        if value is None:
            return None
        return encrypt(value, get_keyring())

    def process_result_value(self, value: Any, dialect: Dialect) -> str | None:
        if value is None:
            return None
        if not is_encrypted(value):
            if self.allow_plaintext_reads:
                return str(value)
            raise PlaintextInEncryptedColumn(f"加密列里读到了明文：{str(value)[:16]!r}…")
        return decrypt(value, get_keyring())


class BlindIndex(TypeDecorator[str]):
    """加密字段的等值查询索引列，存 HMAC。

    source 指向取值的那一列，`register_blind_index_sync()` 装上之后，这一列的值由它自动
    维护，业务代码只管赋源列。source 是必填的：允许不声明配对，就等于允许写出一个永远
    对不上的索引列。

    查询条件传原文（`where(User.phone_index == "13800138000")`），比较值走同一个
    process_bind_param 变成 HMAC，所以对得上。读出来是那串 HMAC，反推不回去，原文从配套
    的 EncryptedStr 列取。

    长度固定 64（HMAC-SHA256 的十六进制），不给调：留短了会截断，两个不同的值就可能撞成
    同一个索引。
    """

    impl = String(64)
    cache_ok = True

    def __init__(self, source: str) -> None:
        """source 是提供原文的属性名，比如 BlindIndex("phone")。"""
        super().__init__()
        self.source = source

    def process_bind_param(self, value: str | None, dialect: Dialect) -> str | None:
        if value is None:
            return None
        return blind_index(value, get_keyring())

    def process_result_value(self, value: Any, dialect: Dialect) -> str | None:
        return value


def register_blind_index_sync(session_target: Any = Session) -> None:
    """让索引列跟着源列自动走，在建 sessionmaker 的地方调一次。

    不装这个监听器，`phone` 和 `phone_index` 就是两列互不相干的数据，漏赋一个不会报错：
    行照样写进去，索引是 NULL，那个人从此查不到；改了 `phone` 忘了改索引更糟，索引指向
    旧值，新号查不到、旧号查得到。两种都不抛异常，往返读写的测试也全过。

    重复调用不会挂两遍。
    """
    if not event.contains(session_target, "before_flush", _sync_blind_indexes):
        event.listen(session_target, "before_flush", _sync_blind_indexes)


# 每个模型上的 (索引属性名, 源属性名) 配对。按类缓存，否则每次 flush 都要重新反射一遍。
_INDEX_PAIRS: dict[type[Any], tuple[tuple[str, str], ...]] = {}


def _index_pairs(model: type[Any]) -> tuple[tuple[str, str], ...]:
    pairs = _INDEX_PAIRS.get(model)
    if pairs is None:
        pairs = tuple(
            (prop.key, prop.columns[0].type.source)
            for prop in inspect(model).column_attrs
            if isinstance(prop.columns[0].type, BlindIndex)
        )
        _INDEX_PAIRS[model] = pairs
    return pairs


def _sync_blind_indexes(session: Session, flush_context: Any, instances: Any) -> None:
    """flush 之前把源列的值抄进索引列，HMAC 由 process_bind_param 算。

    只在源列真的改过时才抄。无条件抄的话，改个用户名也会把索引列标成脏的，每次
    UPDATE 都白带一列。
    """
    for obj in list(session.new) + list(session.dirty):
        pairs = _index_pairs(type(obj))
        if not pairs:
            continue
        state = inspect(obj)
        for index_attr, source_attr in pairs:
            if state.attrs[source_attr].history.has_changes():
                setattr(obj, index_attr, getattr(obj, source_attr))
