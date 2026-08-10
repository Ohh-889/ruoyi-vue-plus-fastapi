from app.infra.db import AuditedBase, Base, TenantBase

# 只导入不使用：模型要先注册进 metadata，下面的断言才看得到它们。
from app.modules.client import models as client_models  # noqa: F401
from app.modules.config import models as config_models  # noqa: F401
from app.modules.dept.models import Dept
from app.modules.dict import models as dict_models  # noqa: F401
from app.modules.logininfor import models as logininfor_models  # noqa: F401
from app.modules.notice import models as notice_models  # noqa: F401
from app.modules.notification import models as notification_models  # noqa: F401
from app.modules.operlog import models as operlog_models  # noqa: F401
from app.modules.oss import models as oss_models  # noqa: F401
from app.modules.tenant import models as tenant_models  # noqa: F401
from app.modules.user.models import User


def test_abstract_bases_do_not_create_tables() -> None:
    """漏写 __abstract__ 会凭空多出一张表，而且 autogenerate 会照着它生成迁移。"""
    assert AuditedBase.__abstract__
    assert TenantBase.__abstract__
    assert set(Base.metadata.tables) == {
        "sys_client",
        "sys_config",
        "sys_logininfor",
        "sys_oper_log",
        "sys_user",
        "sys_user_post",
        "sys_user_role",
        "sys_dept",
        "sys_dict_data",
        "sys_dict_type",
        "sys_menu",
        "sys_notice",
        "sys_notify_bcast_state",
        "sys_notify_cursor",
        "sys_notify_delivery",
        "sys_notify_event",
        "sys_notify_inbox",
        "sys_notify_msg",
        "sys_notify_msg_revision",
        "sys_notify_preference",
        "sys_notify_task",
        "sys_oss",
        "sys_oss_config",
        "sys_post",
        "sys_role",
        "sys_role_dept",
        "sys_role_menu",
        "sys_tenant",
        "sys_tenant_package",
    }


def test_a_tenant_table_gets_the_audit_and_tenant_columns() -> None:
    columns = set(Base.metadata.tables["sys_dept"].columns.keys())

    assert {"tenant_id", "create_dept", "create_by", "update_by", "created_at", "updated_at"} <= (
        columns
    )


def test_soft_delete_is_opt_in_not_baked_into_the_base() -> None:
    """并进基类的话，字典、公告、岗位这些没有软删除的表会凭空多一列没人维护的 del_flag。"""
    assert not hasattr(TenantBase, "del_flag")
    assert hasattr(User, "del_flag")
    assert hasattr(Dept, "del_flag")
