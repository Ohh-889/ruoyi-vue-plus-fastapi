"""seed initial tenant dept and admin

Revision ID: e0e24c0f6755
Revises: 449547551283
Create Date: 2026-07-28 17:47:02.079846

初始数据：默认租户 000000、组织架构树、超级管理员账号。

这三样在同一条迁移里。部门行带着 tenant_id='000000'，admin 挂在 103 号部门下，103 号部门的
负责人又是 admin。拆成三条的话，中间停在任何一步都是引用了不存在数据的半成品。

**这里不 import ORM 模型。** 模型跟着代码演进，而迁移是历史快照：今天 Dept 有 ancestors，
半年后这列改了名，这条迁移就会在新环境上炸，而它本该原样重现当时的状态。所以用 sa.table()
声明当时那一刻的列。

没声明的列（del_flag、status、created_at、updated_at）走数据库默认值。

接管一个已经有数据的库时用 `alembic stamp head` 跳过这条，别让它往里插。
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e0e24c0f6755"
down_revision: Union[str, Sequence[str], None] = "449547551283"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


DEFAULT_TENANT_ID = "000000"
SUPER_ADMIN_ID = 1
ADMIN_DEPT_ID = 103

# 部门 id 写死。sys_user.dept_id 和以后角色的数据权限范围都按 id 引用它们，靠自增分配的话每个
# 环境的 id 都不一样，那些引用得跟着改。插完 MySQL 的自增计数器会跳到 110。
#
# RuoYi 那份初始数据里每个部门都带着同一个假手机号和假邮箱，这里没抄，留 NULL。
_DEPTS = [
    (100, 0, "0", "XXX科技", 0, None),
    (101, 100, "0,100", "深圳总公司", 1, None),
    (102, 100, "0,100", "长沙分公司", 2, None),
    (103, 101, "0,100,101", "研发部门", 1, SUPER_ADMIN_ID),
    (104, 101, "0,100,101", "市场部门", 2, None),
    (105, 101, "0,100,101", "测试部门", 3, None),
    (106, 101, "0,100,101", "财务部门", 4, None),
    (107, 101, "0,100,101", "运维部门", 5, None),
    (108, 102, "0,100,102", "市场部门", 1, None),
    (109, 102, "0,100,102", "财务部门", 2, None),
]

sys_tenant = sa.table(
    "sys_tenant",
    sa.column("id", sa.BigInteger),
    sa.column("tenant_id", sa.String),
    sa.column("contact_user_name", sa.String),
    sa.column("company_name", sa.String),
    sa.column("intro", sa.String),
    sa.column("account_count", sa.Integer),
    sa.column("create_by", sa.BigInteger),
)

sys_dept = sa.table(
    "sys_dept",
    sa.column("dept_id", sa.BigInteger),
    sa.column("tenant_id", sa.String),
    sa.column("parent_id", sa.BigInteger),
    sa.column("ancestors", sa.String),
    sa.column("dept_name", sa.String),
    sa.column("order_num", sa.Integer),
    sa.column("leader", sa.BigInteger),
    sa.column("create_by", sa.BigInteger),
)

sys_user = sa.table(
    "sys_user",
    sa.column("user_id", sa.BigInteger),
    sa.column("tenant_id", sa.String),
    sa.column("dept_id", sa.BigInteger),
    sa.column("username", sa.String),
    sa.column("nickname", sa.String),
    sa.column("user_type", sa.String),
    sa.column("password", sa.String),
    sa.column("remark", sa.String),
    sa.column("create_by", sa.BigInteger),
)


def upgrade() -> None:
    op.bulk_insert(
        sys_tenant,
        [
            {
                "id": 1,
                "tenant_id": DEFAULT_TENANT_ID,
                "contact_user_name": "管理组",
                "company_name": "XXX有限公司",
                "intro": "多租户通用后台管理系统",
                # -1 表示用户数不限
                "account_count": -1,
                "create_by": SUPER_ADMIN_ID,
            }
        ],
    )

    op.bulk_insert(
        sys_dept,
        [
            {
                "dept_id": dept_id,
                "tenant_id": DEFAULT_TENANT_ID,
                "parent_id": parent_id,
                "ancestors": ancestors,
                "dept_name": name,
                "order_num": order_num,
                "leader": leader,
                "create_by": SUPER_ADMIN_ID,
            }
            for dept_id, parent_id, ancestors, name, order_num, leader in _DEPTS
        ],
    )

    op.bulk_insert(
        sys_user,
        [
            {
                "user_id": SUPER_ADMIN_ID,
                "tenant_id": DEFAULT_TENANT_ID,
                "dept_id": ADMIN_DEPT_ID,
                "username": "admin",
                "nickname": "超级管理员",
                "user_type": "sys_user",
                # 密码留空，不内置默认口令。开源项目预置一个人人都知道的密码等于所有部署共用
                # 同一个后门，而且没人记得改。空串在 verify_password 下永远返回 False，装完必须
                # 先设密码才登得进去，做法见 README。
                "password": "",
                "remark": "管理员",
                "create_by": SUPER_ADMIN_ID,
            }
        ],
    )


def downgrade() -> None:
    # 按 id 精确删，只删这条迁移插进去的行。整表 delete 会把系统用起来之后建的数据一起清掉。
    op.execute(sys_user.delete().where(sys_user.c.user_id == SUPER_ADMIN_ID))
    op.execute(sys_dept.delete().where(sys_dept.c.dept_id.in_([dept[0] for dept in _DEPTS])))
    op.execute(sys_tenant.delete().where(sys_tenant.c.tenant_id == DEFAULT_TENANT_ID))
