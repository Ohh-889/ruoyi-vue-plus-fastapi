"""所有 ORM 模型的公共基类。

各模块的 `infrastructure/models.py` 都继承这里的 `Base`，Alembic 也认这一份
`Base.metadata`。分成两份 metadata 的话，autogenerate 只能看见其中一份，另一份的表会被
当成"库里多出来的表"生成 drop。

命名约定必须在建表之前定下来。不给约定时 MySQL 会自己编约束名（`fk_xxx_1`），同一张表在
不同环境生成的名字可能不同，降级脚本里的 `drop_constraint("...")` 就会找不到目标。已经建过
的表再改这里不会自动改名，只影响之后新建的约束。
"""

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
