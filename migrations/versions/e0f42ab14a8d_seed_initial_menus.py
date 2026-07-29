"""seed initial menus

Revision ID: e0f42ab14a8d
Revises: 35760c086d6a
Create Date: 2026-07-29

初始化 RuoYi 菜单、页面和按钮权限数据。

数据使用竖线分隔，空字段表示空字符串，\\N 表示 NULL。创建时间和更新时间使用 sys_menu 的
CURRENT_TIMESTAMP 默认值。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e0f42ab14a8d"
down_revision: str | Sequence[str] | None = "35760c086d6a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_MENU_DATA = r"""1|系统管理|0|1|system|\N||1|0|M|0|0||system|103|1|系统管理目录
6|租户管理|0|2|tenant|\N||1|0|M|0|0||chart|103|1|租户管理目录
2|系统监控|0|3|monitor|\N||1|0|M|0|0||monitor|103|1|系统监控目录
3|系统工具|0|4|tool|\N||1|0|M|0|0||tool|103|1|系统工具目录
4|PLUS官网|0|5|https://gitee.com/dromara/RuoYi-Vue-Plus|\N||0|0|M|0|0||guide|103|1|RuoYi-Vue-Plus官网地址
5|测试菜单|0|5|demo|\N||1|0|M|0|0||star|103|1|测试菜单
100|用户管理|1|1|user|system/user/index||1|0|C|0|0|system:user:list|user|103|1|用户管理菜单
101|角色管理|1|2|role|system/role/index||1|0|C|0|0|system:role:list|peoples|103|1|角色管理菜单
102|菜单管理|1|3|menu|system/menu/index||1|0|C|0|0|system:menu:list|tree-table|103|1|菜单管理菜单
103|部门管理|1|4|dept|system/dept/index||1|0|C|0|0|system:dept:list|tree|103|1|部门管理菜单
104|岗位管理|1|5|post|system/post/index||1|0|C|0|0|system:post:list|post|103|1|岗位管理菜单
105|字典管理|1|6|dict|system/dict/index||1|0|C|0|0|system:dict:list|dict|103|1|字典管理菜单
106|参数设置|1|7|config|system/config/index||1|0|C|0|0|system:config:list|edit|103|1|参数设置菜单
107|通知公告|1|8|notice|system/notice/index||1|0|C|0|0|system:notice:list|message|103|1|通知公告菜单
108|日志管理|1|9|log|||1|0|M|0|0||log|103|1|日志管理菜单
109|在线用户|2|1|online|monitor/online/index||1|0|C|0|0|monitor:online:list|online|103|1|在线用户菜单
113|缓存监控|2|5|cache|monitor/cache/index||1|0|C|0|0|monitor:cache:list|redis|103|1|缓存监控菜单
115|代码生成|3|2|gen|tool/gen/index||1|0|C|0|0|tool:gen:list|code|103|1|代码生成菜单
121|租户管理|6|1|tenant|system/tenant/index||1|0|C|0|0|system:tenant:list|list|103|1|租户管理菜单
122|租户套餐管理|6|2|tenantPackage|system/tenantPackage/index||1|0|C|0|0|system:tenantPackage:list|form|103|1|租户套餐管理菜单
123|客户端管理|1|11|client|system/client/index||1|0|C|0|0|system:client:list|international|103|1|客户端管理菜单
116|修改生成配置|3|2|gen-edit/index/:tableId|tool/gen/editTable||1|1|C|1|0|tool:gen:edit|#|103|1|/tool/gen
130|分配用户|1|2|role-auth/user/:roleId|system/role/authUser||1|1|C|1|0|system:role:edit|#|103|1|/system/role
131|分配角色|1|1|user-auth/role/:userId|system/user/authRole||1|1|C|1|0|system:user:edit|#|103|1|/system/user
132|字典数据|1|6|dict-data/index/:dictId|system/dict/data||1|1|C|1|0|system:dict:list|#|103|1|/system/dict
133|文件配置管理|1|10|oss-config/index|system/oss/config||1|1|C|1|0|system:ossConfig:list|#|103|1|/system/oss
117|Admin监控|2|5|Admin|monitor/admin/index||1|0|C|0|0|monitor:admin:list|dashboard|103|1|Admin监控菜单
118|文件管理|1|10|oss|system/oss/index||1|0|C|0|0|system:oss:list|upload|103|1|文件管理菜单
120|任务调度中心|2|6|snailjob|monitor/snailjob/index||1|0|C|0|0|monitor:snailjob:list|job|103|1|SnailJob控制台菜单
500|操作日志|108|1|operlog|monitor/operlog/index||1|0|C|0|0|monitor:operlog:list|form|103|1|操作日志菜单
501|登录日志|108|2|logininfor|monitor/logininfor/index||1|0|C|0|0|monitor:logininfor:list|logininfor|103|1|登录日志菜单
1001|用户查询|100|1||||1|0|F|0|0|system:user:query|#|103|1|
1002|用户新增|100|2||||1|0|F|0|0|system:user:add|#|103|1|
1003|用户修改|100|3||||1|0|F|0|0|system:user:edit|#|103|1|
1004|用户删除|100|4||||1|0|F|0|0|system:user:remove|#|103|1|
1005|用户导出|100|5||||1|0|F|0|0|system:user:export|#|103|1|
1006|用户导入|100|6||||1|0|F|0|0|system:user:import|#|103|1|
1007|重置密码|100|7||||1|0|F|0|0|system:user:resetPwd|#|103|1|
1008|角色查询|101|1||||1|0|F|0|0|system:role:query|#|103|1|
1009|角色新增|101|2||||1|0|F|0|0|system:role:add|#|103|1|
1010|角色修改|101|3||||1|0|F|0|0|system:role:edit|#|103|1|
1011|角色删除|101|4||||1|0|F|0|0|system:role:remove|#|103|1|
1012|角色导出|101|5||||1|0|F|0|0|system:role:export|#|103|1|
1013|菜单查询|102|1||||1|0|F|0|0|system:menu:query|#|103|1|
1014|菜单新增|102|2||||1|0|F|0|0|system:menu:add|#|103|1|
1015|菜单修改|102|3||||1|0|F|0|0|system:menu:edit|#|103|1|
1016|菜单删除|102|4||||1|0|F|0|0|system:menu:remove|#|103|1|
1017|部门查询|103|1||||1|0|F|0|0|system:dept:query|#|103|1|
1018|部门新增|103|2||||1|0|F|0|0|system:dept:add|#|103|1|
1019|部门修改|103|3||||1|0|F|0|0|system:dept:edit|#|103|1|
1020|部门删除|103|4||||1|0|F|0|0|system:dept:remove|#|103|1|
1021|岗位查询|104|1||||1|0|F|0|0|system:post:query|#|103|1|
1022|岗位新增|104|2||||1|0|F|0|0|system:post:add|#|103|1|
1023|岗位修改|104|3||||1|0|F|0|0|system:post:edit|#|103|1|
1024|岗位删除|104|4||||1|0|F|0|0|system:post:remove|#|103|1|
1025|岗位导出|104|5||||1|0|F|0|0|system:post:export|#|103|1|
1026|字典查询|105|1|#|||1|0|F|0|0|system:dict:query|#|103|1|
1027|字典新增|105|2|#|||1|0|F|0|0|system:dict:add|#|103|1|
1028|字典修改|105|3|#|||1|0|F|0|0|system:dict:edit|#|103|1|
1029|字典删除|105|4|#|||1|0|F|0|0|system:dict:remove|#|103|1|
1030|字典导出|105|5|#|||1|0|F|0|0|system:dict:export|#|103|1|
1031|参数查询|106|1|#|||1|0|F|0|0|system:config:query|#|103|1|
1032|参数新增|106|2|#|||1|0|F|0|0|system:config:add|#|103|1|
1033|参数修改|106|3|#|||1|0|F|0|0|system:config:edit|#|103|1|
1034|参数删除|106|4|#|||1|0|F|0|0|system:config:remove|#|103|1|
1035|参数导出|106|5|#|||1|0|F|0|0|system:config:export|#|103|1|
1036|公告查询|107|1|#|||1|0|F|0|0|system:notice:query|#|103|1|
1037|公告新增|107|2|#|||1|0|F|0|0|system:notice:add|#|103|1|
1038|公告修改|107|3|#|||1|0|F|0|0|system:notice:edit|#|103|1|
1039|公告删除|107|4|#|||1|0|F|0|0|system:notice:remove|#|103|1|
1040|操作查询|500|1|#|||1|0|F|0|0|monitor:operlog:query|#|103|1|
1041|操作删除|500|2|#|||1|0|F|0|0|monitor:operlog:remove|#|103|1|
1042|日志导出|500|4|#|||1|0|F|0|0|monitor:operlog:export|#|103|1|
1043|登录查询|501|1|#|||1|0|F|0|0|monitor:logininfor:query|#|103|1|
1044|登录删除|501|2|#|||1|0|F|0|0|monitor:logininfor:remove|#|103|1|
1045|日志导出|501|3|#|||1|0|F|0|0|monitor:logininfor:export|#|103|1|
1050|账户解锁|501|4|#|||1|0|F|0|0|monitor:logininfor:unlock|#|103|1|
1046|在线查询|109|1|#|||1|0|F|0|0|monitor:online:query|#|103|1|
1047|批量强退|109|2|#|||1|0|F|0|0|monitor:online:batchLogout|#|103|1|
1048|单条强退|109|3|#|||1|0|F|0|0|monitor:online:forceLogout|#|103|1|
1055|生成查询|115|1|#|||1|0|F|0|0|tool:gen:query|#|103|1|
1056|生成修改|115|2|#|||1|0|F|0|0|tool:gen:edit|#|103|1|
1057|生成删除|115|3|#|||1|0|F|0|0|tool:gen:remove|#|103|1|
1058|导入代码|115|2|#|||1|0|F|0|0|tool:gen:import|#|103|1|
1059|预览代码|115|4|#|||1|0|F|0|0|tool:gen:preview|#|103|1|
1060|生成代码|115|5|#|||1|0|F|0|0|tool:gen:code|#|103|1|
1600|文件查询|118|1|#|||1|0|F|0|0|system:oss:query|#|103|1|
1601|文件上传|118|2|#|||1|0|F|0|0|system:oss:upload|#|103|1|
1602|文件下载|118|3|#|||1|0|F|0|0|system:oss:download|#|103|1|
1603|文件删除|118|4|#|||1|0|F|0|0|system:oss:remove|#|103|1|
1620|配置列表|118|5|#|||1|0|F|0|0|system:ossConfig:list|#|103|1|
1621|配置添加|118|6|#|||1|0|F|0|0|system:ossConfig:add|#|103|1|
1622|配置编辑|118|6|#|||1|0|F|0|0|system:ossConfig:edit|#|103|1|
1623|配置删除|118|6|#|||1|0|F|0|0|system:ossConfig:remove|#|103|1|
1606|租户查询|121|1|#|||1|0|F|0|0|system:tenant:query|#|103|1|
1607|租户新增|121|2|#|||1|0|F|0|0|system:tenant:add|#|103|1|
1608|租户修改|121|3|#|||1|0|F|0|0|system:tenant:edit|#|103|1|
1609|租户删除|121|4|#|||1|0|F|0|0|system:tenant:remove|#|103|1|
1610|租户导出|121|5|#|||1|0|F|0|0|system:tenant:export|#|103|1|
1611|租户套餐查询|122|1|#|||1|0|F|0|0|system:tenantPackage:query|#|103|1|
1612|租户套餐新增|122|2|#|||1|0|F|0|0|system:tenantPackage:add|#|103|1|
1613|租户套餐修改|122|3|#|||1|0|F|0|0|system:tenantPackage:edit|#|103|1|
1614|租户套餐删除|122|4|#|||1|0|F|0|0|system:tenantPackage:remove|#|103|1|
1615|租户套餐导出|122|5|#|||1|0|F|0|0|system:tenantPackage:export|#|103|1|
1061|客户端管理查询|123|1|#|||1|0|F|0|0|system:client:query|#|103|1|
1062|客户端管理新增|123|2|#|||1|0|F|0|0|system:client:add|#|103|1|
1063|客户端管理修改|123|3|#|||1|0|F|0|0|system:client:edit|#|103|1|
1064|客户端管理删除|123|4|#|||1|0|F|0|0|system:client:remove|#|103|1|
1065|客户端管理导出|123|5|#|||1|0|F|0|0|system:client:export|#|103|1|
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


def _rows() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for line in _MENU_DATA.splitlines():
        values: list[object] = line.split("|")
        if len(values) != len(_COLUMNS):
            raise ValueError(f"菜单初始化数据列数错误：{line}")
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


def upgrade() -> None:
    op.bulk_insert(sys_menu, _rows())


def downgrade() -> None:
    menu_ids = [row["menu_id"] for row in _rows()]
    op.execute(sys_menu.delete().where(sys_menu.c.menu_id.in_(menu_ids)))
