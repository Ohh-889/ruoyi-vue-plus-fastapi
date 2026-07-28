"""数据库设施：引擎、会话，以及建在它上面的能力。

    base.py     Base / AuditedBase / TenantBase，Alembic 认的也是这份 metadata
    engine.py   异步引擎 + 连接池 + 全局单例
    session.py  会话工厂和请求级会话（事务边界不在这里，见该模块 docstring）
    mixins.py   审计字段和软删除标记
    tenant.py   租户列和当前租户上下文

包根只导出设施本身，通用列走自己的路径：

    from app.infra.db import TenantBase, session_scope
    from app.infra.db.mixins import DelFlag, SoftDeleteMixin

ORM 模型不放这里，跟着各自的业务模块走（`<模块>/infrastructure/models.py`）。
"""

from app.infra.db.base import AuditedBase, Base, TenantBase
from app.infra.db.engine import close_engine, get_engine, set_engine
from app.infra.db.session import get_session_factory, reset_session_factory, session_scope

__all__ = [
    "AuditedBase",
    "Base",
    "TenantBase",
    "close_engine",
    "get_engine",
    "get_session_factory",
    "reset_session_factory",
    "session_scope",
    "set_engine",
]
