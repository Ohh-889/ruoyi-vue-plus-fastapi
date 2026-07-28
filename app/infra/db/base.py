"""所有 ORM 模型的公共基类。

三个基类按"带哪些公共列"分，对应 RuoYi 的 BaseEntity / TenantEntity：

    Base          裸表，关联表和日志表用（sys_user_role 这类只有两个外键）
    AuditedBase   带审计字段，全局表用（菜单、租户表自己）
    TenantBase    带审计字段和租户列，业务表用

软删除**不并进这几个基类**，它是正交的：RuoYi 有 10 张表带租户和审计，其中只有 4 张带
@TableLogic。合并会给字典、公告、岗位这些表凭空加一列没人维护的 del_flag。要软删除就自己
加上 SoftDeleteMixin：

    class User(SoftDeleteMixin, TenantBase): ...
    class DictType(TenantBase): ...

Alembic 认的是 `Base.metadata` 这一份。分成两份 metadata 的话，autogenerate 只能看见其中一
份，另一份的表会被当成"库里多出来的表"生成 drop。

命名约定必须在建表之前定下来。不给约定时 MySQL 会自己编约束名（`fk_xxx_1`），同一张表在
不同环境生成的名字可能不同，降级脚本里的 `drop_constraint("...")` 就会找不到目标。已经建过
的表再改这里不会自动改名，只影响之后新建的约束。
"""

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

from app.infra.db.mixins import AuditMixin
from app.infra.db.tenant import TenantScoped

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class AuditedBase(AuditMixin, Base):
    """带审计字段的表。

    __abstract__ 是给 SQLAlchemy 看的：不给它建表，只把列传给子类。漏写会因为没有
    __tablename__ 直接报错，不至于悄悄多出一张表。
    """

    __abstract__ = True


class TenantBase(TenantScoped, AuditedBase):
    """带审计字段和租户列的表。绝大多数业务表用这个。"""

    __abstract__ = True
