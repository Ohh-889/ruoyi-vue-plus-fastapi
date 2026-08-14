"""rebuild demo role grants

Revision ID: e2b7c4d19f06
Revises: c3d5a9f18e70
Create Date: 2026-08-14

把两个数据权限演示角色的菜单授权修回可用状态。上一条迁移删菜单时带出来的两个后果，靠数据
本身修不回来，只能显式重建。

**role 4（test2，仅本人）授权被清空了。** 它在初始数据里一共 13 条授权：测试菜单目录 5 和
demo 单表/树表 1500-1511，全在上一条迁移的删除清单里。跑完之后这个角色剩 0 条菜单，挂着它
的 `test1` 账号登进去是空白侧边栏。这里重建成一套能验证"仅本人"数据范围的最小授权。

**role 3（test1，本部门及以下）拿着菜单管理，但进不去。** `/system/menu/list` 除了
`system:menu:list` 还卡一道 `require_role(superadmin | admin)`，而这个角色的标识是 test1。
`getRouters` 不认那道角色门槛，所以路由照发，点进去 403。授权里留着它只会让人以为是 bug，
这里撤掉。`system:menu:query`（按钮 1013）保留：角色管理页的"分配菜单"树卡的是这个码，
而那条接口不卡角色。

两个角色改完都满足"菜单授权必须闭合到根"——父目录跟着子菜单一起在授权里，否则路由表建不出来
（见 `app/modules/menu/hierarchy.py`）。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e2b7c4d19f06"
down_revision: str | Sequence[str] | None = "c3d5a9f18e70"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# role 4 重建后的授权。目录 1 必须在里面，否则这几个页面一个都渲染不出来。
#
#   1     系统管理（目录）
#   100   用户管理    + 1001 用户查询
#   103   部门管理    + 1017 部门查询
#   104   岗位管理    + 1021 岗位查询
#
# 只给查询不给增删改：这个角色是用来验证"仅本人"数据范围的，它该证明的是列表里只剩自己那几
# 行，不是能改多少东西。岗位那一支不能省——用户管理页要调 `/system/post/optionselect` 拿岗位
# 下拉，那条接口卡 `system:post:query`，缺了整个页面打不开。
_ROLE4_MENU_IDS = (1, 100, 103, 104, 1001, 1017, 1021)

# role 3 撤掉的：菜单管理页和它的增改删按钮。1013（菜单查询）不在里面，理由见模块 docstring。
_ROLE3_REVOKED = (102, 1014, 1015, 1016)

sys_role_menu = sa.table(
    "sys_role_menu",
    sa.column("role_id", sa.BigInteger),
    sa.column("menu_id", sa.BigInteger),
)


def upgrade() -> None:
    # 整体覆盖而不是补差：这条迁移可能落在已经被人手工改过的库上，按差量写要先知道现状。
    op.execute(sys_role_menu.delete().where(sys_role_menu.c.role_id == 4))
    op.bulk_insert(
        sys_role_menu, [{"role_id": 4, "menu_id": menu_id} for menu_id in _ROLE4_MENU_IDS]
    )

    op.execute(
        sys_role_menu.delete().where(
            sa.and_(
                sys_role_menu.c.role_id == 3,
                sys_role_menu.c.menu_id.in_(_ROLE3_REVOKED),
            )
        )
    )


def downgrade() -> None:
    op.execute(sys_role_menu.delete().where(sys_role_menu.c.role_id == 4))
    # 不把 role 4 的初始授权（5、1500-1511）插回来：那些菜单在上一条迁移里已经删了，插回来
    # 是一批指向不存在菜单的授权。降级到这一步时它本来就是空的，还原成空才是对的。

    op.bulk_insert(
        sys_role_menu, [{"role_id": 3, "menu_id": menu_id} for menu_id in _ROLE3_REVOKED]
    )
