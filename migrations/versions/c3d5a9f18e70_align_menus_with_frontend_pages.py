"""align menus with the frontend pages

Revision ID: c3d5a9f18e70
Revises: a3f9c15d7e26
Create Date: 2026-08-14

把 sys_menu 对齐 ruoyi-plus-fast 前端真实存在的页面：删掉没有页面的菜单，改掉路径写法对
不上的几条，图标换成 iconify 名。

前端的路由树是编译期从 `src/pages` 生成的，后端下发的每条路由拿 path 去那棵树里找，找不到
的整支丢掉，子菜单跟着一起没。所以"页面不存在"和"路径写错一个字母"在界面上是同一个现象：
那条菜单根本不出现。图标同理，前端把 icon 原样交给 iconify 渲染，RuoYi 那套 svg 名
（system、peoples、tree-table）在这个前端里没有对应资源，渲染出来是空白。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3d5a9f18e70"
down_revision: str | Sequence[str] | None = "a3f9c15d7e26"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# 被删掉的菜单，格式和列序与 e0f42ab14a8d 的初始数据完全一致，downgrade 靠它原样插回去。
# 空字段是空字符串，\N 是 NULL。
_DELETED_MENU_DATA = r"""3|系统工具|0|4|tool|\N||1|0|M|0|0||tool|103|1|系统工具目录
4|PLUS官网|0|5|https://gitee.com/dromara/RuoYi-Vue-Plus|\N||0|0|M|0|0||guide|103|1|RuoYi-Vue-Plus官网地址
5|测试菜单|0|5|demo|\N||1|0|M|0|0||star|103|1|测试菜单
115|代码生成|3|2|gen|tool/gen/index||1|0|C|0|0|tool:gen:list|code|103|1|代码生成菜单
116|修改生成配置|3|2|gen-edit/index/:tableId|tool/gen/editTable||1|1|C|1|0|tool:gen:edit|#|103|1|/tool/gen
117|Admin监控|2|5|Admin|monitor/admin/index||1|0|C|0|0|monitor:admin:list|dashboard|103|1|Admin监控菜单
120|任务调度中心|2|6|snailjob|monitor/snailjob/index||1|0|C|0|0|monitor:snailjob:list|job|103|1|SnailJob控制台菜单
130|分配用户|1|2|role-auth/user/:roleId|system/role/authUser||1|1|C|1|0|system:role:edit|#|103|1|/system/role
131|分配角色|1|1|user-auth/role/:userId|system/user/authRole||1|1|C|1|0|system:user:edit|#|103|1|/system/user
132|字典数据|1|6|dict-data/index/:dictId|system/dict/data||1|1|C|1|0|system:dict:list|#|103|1|/system/dict
1055|生成查询|115|1|#|||1|0|F|0|0|tool:gen:query|#|103|1|
1056|生成修改|115|2|#|||1|0|F|0|0|tool:gen:edit|#|103|1|
1057|生成删除|115|3|#|||1|0|F|0|0|tool:gen:remove|#|103|1|
1058|导入代码|115|2|#|||1|0|F|0|0|tool:gen:import|#|103|1|
1059|预览代码|115|4|#|||1|0|F|0|0|tool:gen:preview|#|103|1|
1060|生成代码|115|5|#|||1|0|F|0|0|tool:gen:code|#|103|1|
1500|测试单表|5|1|demo|demo/demo/index||1|0|C|0|0|demo:demo:list|#|103|1|测试单表菜单
1501|测试单表查询|1500|1|#|||1|0|F|0|0|demo:demo:query|#|103|1|
1502|测试单表新增|1500|2|#|||1|0|F|0|0|demo:demo:add|#|103|1|
1503|测试单表修改|1500|3|#|||1|0|F|0|0|demo:demo:edit|#|103|1|
1504|测试单表删除|1500|4|#|||1|0|F|0|0|demo:demo:remove|#|103|1|
1505|测试单表导出|1500|5|#|||1|0|F|0|0|demo:demo:export|#|103|1|
1506|测试树表|5|1|tree|demo/tree/index||1|0|C|0|0|demo:tree:list|#|103|1|测试树表菜单
1507|测试树表查询|1506|1|#|||1|0|F|0|0|demo:tree:query|#|103|1|
1508|测试树表新增|1506|2|#|||1|0|F|0|0|demo:tree:add|#|103|1|
1509|测试树表修改|1506|3|#|||1|0|F|0|0|demo:tree:edit|#|103|1|
1510|测试树表删除|1506|4|#|||1|0|F|0|0|demo:tree:remove|#|103|1|
1511|测试树表导出|1506|5|#|||1|0|F|0|0|demo:tree:export|#|103|1|"""

# 前端没有对应页面，整支删掉的原因，按上面数据里的顺序：
#   3 / 115 / 116 / 1055-1060  代码生成整套没有移植，前端没有 /tool
#   4                          外链菜单这个前端不渲染，path 是个 URL，匹配不上任何路由
#   5 / 1500-1511              RuoYi 的 demo 单表和树表，前端没有 /demo
#   117 / 120                  Admin 监控和 SnailJob 控制台，两个都是外部服务的页面
#   130 / 131 / 132            分配用户、分配角色、字典数据，前端做成了页内弹窗，没有独立路由

# 菜单 id -> ((列名, 改前, 改后), ...)。upgrade 写第三项，downgrade 写第二项，两边共用一张表
# 才不会漏掉某一列的回滚。
#
# 图标取自各页面 `createFileRoute` 的 staticData.menu.icon，前端自己就是这么标的。
_MENU_CHANGES: dict[int, tuple[tuple[str, object, object], ...]] = {
    1: (("icon", "system", "ph:users-four"),),
    # 顶级三个目录的先后跟着前端 layout 的 order 走：系统管理、系统监控、租户管理。
    2: (("icon", "monitor", "ph:gauge"), ("order_num", 3, 2)),
    6: (("icon", "chart", "ph:city"), ("order_num", 2, 3)),
    100: (("icon", "user", "ph:users-three"),),
    101: (("icon", "peoples", "ph:shield-check"),),
    102: (("icon", "tree-table", "ph:list-dashes"),),
    103: (("icon", "tree", "ph:buildings"),),
    104: (("icon", "post", "ph:briefcase"),),
    105: (("icon", "dict", "ph:book-open-text"),),
    106: (("icon", "edit", "ph:sliders-horizontal"),),
    107: (("icon", "message", "ph:bell-ringing"),),
    108: (("icon", "log", "ph:notebook"),),
    109: (("icon", "online", "ph:users-three"),),
    113: (("icon", "redis", "ph:database"),),
    118: (("icon", "upload", "ph:folders"),),
    # 上一级目录已经叫租户管理了，这条跟着前端叫租户列表，否则菜单里是两层同名。
    121: (
        ("icon", "list", "ph:building"),
        ("menu_name", "租户管理", "租户列表"),
        ("path", "tenant", "list"),
    ),
    122: (
        ("icon", "form", "ph:package"),
        ("path", "tenantPackage", "package"),
    ),
    123: (("icon", "international", "ph:devices"),),
    # 隐藏页，从文件管理里点进去。remark 已经是 /system/oss，前端拿它高亮父菜单。
    133: (
        ("icon", "#", "ph:gear-six"),
        ("path", "oss-config/index", "oss-config"),
    ),
    500: (("icon", "form", "ph:file-text"),),
    501: (
        ("icon", "logininfor", "ph:sign-in"),
        ("path", "logininfor", "logininfo"),
    ),
}

# 初始数据里授权过这些菜单的角色。upgrade 按 menu_id 整列删（连运行时授权的一起清掉，菜单
# 都没了，留着只会让角色授权树上出现点不开的节点），downgrade 只还原这里登记的这几条。
_SEEDED_ROLE_MENUS: dict[int, tuple[int, ...]] = {
    3: (5, 130, 131, 132, *range(1500, 1512)),
    4: (5, *range(1500, 1512)),
}

_COLUMNS = (
    "menu_id",
    "menu_name",
    "parent_id",
    "order_num",
    "path",
    "component",
    "query_param",
    "is_frame",
    "is_cache",
    "menu_type",
    "visible",
    "status",
    "perms",
    "icon",
    "create_dept",
    "create_by",
    "remark",
)
_INTEGER_COLUMNS = {
    "menu_id",
    "parent_id",
    "order_num",
    "is_frame",
    "is_cache",
    "create_dept",
    "create_by",
}


def _deleted_rows() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for line in _DELETED_MENU_DATA.splitlines():
        values: list[object] = line.split("|")
        if len(values) != len(_COLUMNS):
            raise ValueError(f"菜单数据列数错误：{line}")
        row = dict(zip(_COLUMNS, values, strict=True))
        for column in _INTEGER_COLUMNS:
            row[column] = int(row[column])
        for column, value in row.items():
            if value == r"\N":
                row[column] = None
        row["update_by"] = None
        rows.append(row)
    return rows


sys_menu = sa.table(
    "sys_menu",
    sa.column("menu_id", sa.BigInteger),
    sa.column("menu_name", sa.String),
    sa.column("parent_id", sa.BigInteger),
    sa.column("order_num", sa.Integer),
    sa.column("path", sa.String),
    sa.column("component", sa.String),
    sa.column("query_param", sa.String),
    sa.column("is_frame", sa.Integer),
    sa.column("is_cache", sa.Integer),
    sa.column("menu_type", sa.String),
    sa.column("visible", sa.String),
    sa.column("status", sa.String),
    sa.column("perms", sa.String),
    sa.column("icon", sa.String),
    sa.column("create_dept", sa.BigInteger),
    sa.column("create_by", sa.BigInteger),
    sa.column("update_by", sa.BigInteger),
    sa.column("remark", sa.String),
)

sys_role_menu = sa.table(
    "sys_role_menu",
    sa.column("role_id", sa.BigInteger),
    sa.column("menu_id", sa.BigInteger),
)


def _apply_changes(*, forward: bool) -> None:
    for menu_id, changes in _MENU_CHANGES.items():
        values = {column: (after if forward else before) for column, before, after in changes}
        op.execute(sys_menu.update().where(sys_menu.c.menu_id == menu_id).values(**values))


def upgrade() -> None:
    menu_ids = [row["menu_id"] for row in _deleted_rows()]
    op.execute(sys_role_menu.delete().where(sys_role_menu.c.menu_id.in_(menu_ids)))
    op.execute(sys_menu.delete().where(sys_menu.c.menu_id.in_(menu_ids)))
    _apply_changes(forward=True)


def downgrade() -> None:
    _apply_changes(forward=False)
    op.bulk_insert(sys_menu, _deleted_rows())
    op.bulk_insert(
        sys_role_menu,
        [
            {"role_id": role_id, "menu_id": menu_id}
            for role_id, menu_ids in _SEEDED_ROLE_MENUS.items()
            for menu_id in menu_ids
        ],
    )
