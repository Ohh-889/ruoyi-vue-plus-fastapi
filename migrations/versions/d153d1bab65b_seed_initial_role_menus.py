"""seed initial role menus

Revision ID: d153d1bab65b
Revises: 65abcb565e93
Create Date: 2026-07-29

初始化默认角色和菜单的关联关系。

其中 15 个工作流菜单 ID 来自 RuoYi 的 ry_workflow.sql，需在启用工作流模块时
配套初始化对应菜单数据。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d153d1bab65b"
down_revision: str | Sequence[str] | None = "65abcb565e93"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_ROLE_MENUS = {
    3: (
        1,
        5,
        100,
        101,
        102,
        103,
        104,
        105,
        106,
        107,
        108,
        118,
        123,
        130,
        131,
        132,
        133,
        500,
        501,
        1001,
        1002,
        1003,
        1004,
        1005,
        1006,
        1007,
        1008,
        1009,
        1010,
        1011,
        1012,
        1013,
        1014,
        1015,
        1016,
        1017,
        1018,
        1019,
        1020,
        1021,
        1022,
        1023,
        1024,
        1025,
        1026,
        1027,
        1028,
        1029,
        1030,
        1031,
        1032,
        1033,
        1034,
        1035,
        1036,
        1037,
        1038,
        1039,
        1040,
        1041,
        1042,
        1043,
        1044,
        1045,
        1050,
        1061,
        1062,
        1063,
        1064,
        1065,
        1500,
        1501,
        1502,
        1503,
        1504,
        1505,
        1506,
        1507,
        1508,
        1509,
        1510,
        1511,
        1600,
        1601,
        1602,
        1603,
        1620,
        1621,
        1622,
        1623,
        11616,
        11618,
        11619,
        11622,
        11623,
        11629,
        11632,
        11633,
        11638,
        11639,
        11640,
        11641,
        11642,
        11643,
        11701,
    ),
    4: (
        5,
        1500,
        1501,
        1502,
        1503,
        1504,
        1505,
        1506,
        1507,
        1508,
        1509,
        1510,
        1511,
    ),
}

sys_role_menu = sa.table(
    "sys_role_menu",
    sa.column("role_id", sa.BigInteger),
    sa.column("menu_id", sa.BigInteger),
)


def upgrade() -> None:
    op.bulk_insert(
        sys_role_menu,
        [
            {
                "role_id": role_id,
                "menu_id": menu_id,
            }
            for role_id, menu_ids in _ROLE_MENUS.items()
            for menu_id in menu_ids
        ],
    )


def downgrade() -> None:
    op.execute(
        sys_role_menu.delete().where(
            sa.or_(
                *[
                    sa.and_(
                        sys_role_menu.c.role_id == role_id,
                        sys_role_menu.c.menu_id == menu_id,
                    )
                    for role_id, menu_ids in _ROLE_MENUS.items()
                    for menu_id in menu_ids
                ]
            )
        )
    )
