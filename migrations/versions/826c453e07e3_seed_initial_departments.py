"""seed initial departments

Revision ID: 826c453e07e3
Revises: 449547551283
Create Date: 2026-07-28 17:54:02.980838

组织架构初始数据

**这里不 import ORM 模型。** 模型跟着代码演进，而迁移是历史快照：今天 Dept 有 ancestors，
半年后这列改了名，这条迁移就会在新环境上炸，而它本该原样重现当时的状态。所以用 sa.table()
声明当时那一刻的列。

没声明的列（dept_category、status、del_flag、update_by）使用 NULL 或数据库默认值；
created_at、updated_at 使用当前表定义的 CURRENT_TIMESTAMP 默认值。

这些行的 tenant_id 是 '000000'，103 号部门的负责人写的是 1 号用户 —— 两者都还没有对应的行，
租户和账号的初始数据各归各的模块，另外写。没有外键，所以插得进去。

接管一个已经有数据的库时用 `alembic stamp head` 跳过，别让它往里插。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "826c453e07e3"
down_revision: str | Sequence[str] | None = "449547551283"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


DEFAULT_TENANT_ID = "000000"
SUPER_ADMIN_ID = 1
ADMIN_DEPT_ID = 103
DEFAULT_PHONE = "15888888888"
DEFAULT_EMAIL = "xxx@qq.com"

# 部门 id 写死。sys_user.dept_id 和以后角色的数据权限范围都按 id 引用它们，靠自增分配的话每个
# 环境的 id 都不一样，那些引用得跟着改。插完 MySQL 的自增计数器会跳到 110。
#
_DEPTS = [
    # dept_id, parent_id, ancestors, dept_name, order_num, leader
    (100, 0, "0", "XXX科技", 0, None),
    (101, 100, "0,100", "深圳总公司", 1, None),
    (102, 100, "0,100", "长沙分公司", 2, None),
    (103, 101, "0,100,101", "研发部门", 1, 1),
    (104, 101, "0,100,101", "市场部门", 2, None),
    (105, 101, "0,100,101", "测试部门", 3, None),
    (106, 101, "0,100,101", "财务部门", 4, None),
    (107, 101, "0,100,101", "运维部门", 5, None),
    (108, 102, "0,100,102", "市场部门", 1, None),
    (109, 102, "0,100,102", "财务部门", 2, None),
]

sys_dept = sa.table(
    "sys_dept",
    sa.column("dept_id", sa.BigInteger),
    sa.column("tenant_id", sa.String),
    sa.column("parent_id", sa.BigInteger),
    sa.column("ancestors", sa.String),
    sa.column("dept_name", sa.String),
    sa.column("order_num", sa.Integer),
    sa.column("leader", sa.BigInteger),
    sa.column("phone", sa.String),
    sa.column("email", sa.String),
    sa.column("create_dept", sa.BigInteger),
    sa.column("create_by", sa.BigInteger),
)


def upgrade() -> None:
    op.bulk_insert(
        sys_dept,
        [
            {
                "dept_id": dept_id,
                "tenant_id": DEFAULT_TENANT_ID,
                "parent_id": parent_id,
                "ancestors": ancestors,
                "dept_name": dept_name,
                "order_num": order_num,
                "leader": leader,
                "phone": DEFAULT_PHONE,
                "email": DEFAULT_EMAIL,
                "create_dept": ADMIN_DEPT_ID,
                "create_by": SUPER_ADMIN_ID,
            }
            for dept_id, parent_id, ancestors, dept_name, order_num, leader in _DEPTS
        ],
    )


def downgrade() -> None:
    # 按 id 精确删，只删这条迁移插进去的行。整表 delete 会把系统用起来之后建的部门一起清掉。
    op.execute(sys_dept.delete().where(sys_dept.c.dept_id.in_([dept[0] for dept in _DEPTS])))
