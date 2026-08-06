"""seed initial dicts

Revision ID: e07b5c1a8d64
Revises: c4a1f0d92b3e
Create Date: 2026-08-06

初始化默认租户的字典，取值和主键都照搬 RuoYi 的初始数据：迁过来的前端按 `dictType` 取字典、
按 `dictValue` 匹配标签，改一个值就有一列显示不出中文。

主键的空档（类型缺 4/5，数据缺 8~11）也照搬。补齐会让两边的库对不上，排查时多一层换算。

这里使用 sa.table() 描述迁移创建时的历史列，不依赖以后可能发生变化的 ORM 模型。创建时间和
更新时间使用两张表的 CURRENT_TIMESTAMP 默认值。

接管一个已经有数据的库时用 `alembic stamp head` 跳过，别让它往里插。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e07b5c1a8d64"
down_revision: str | Sequence[str] | None = "c4a1f0d92b3e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


DEFAULT_TENANT_ID = "000000"
ADMIN_DEPT_ID = 103
SUPER_ADMIN_ID = 1

sys_dict_type = sa.table(
    "sys_dict_type",
    sa.column("dict_id", sa.BigInteger),
    sa.column("tenant_id", sa.String),
    sa.column("dict_name", sa.String),
    sa.column("dict_type", sa.String),
    sa.column("create_dept", sa.BigInteger),
    sa.column("create_by", sa.BigInteger),
    sa.column("remark", sa.String),
)

sys_dict_data = sa.table(
    "sys_dict_data",
    sa.column("dict_code", sa.BigInteger),
    sa.column("tenant_id", sa.String),
    sa.column("dict_sort", sa.Integer),
    sa.column("dict_label", sa.String),
    sa.column("dict_value", sa.String),
    sa.column("dict_type", sa.String),
    sa.column("css_class", sa.String),
    sa.column("list_class", sa.String),
    sa.column("is_default", sa.String),
    sa.column("create_dept", sa.BigInteger),
    sa.column("create_by", sa.BigInteger),
    sa.column("remark", sa.String),
)

# (dict_id, dict_name, dict_type, remark)
_TYPES = [
    (1, "用户性别", "sys_user_sex", "用户性别列表"),
    (2, "菜单状态", "sys_show_hide", "菜单状态列表"),
    (3, "系统开关", "sys_normal_disable", "系统开关列表"),
    (6, "系统是否", "sys_yes_no", "系统是否列表"),
    (7, "通知类型", "sys_notice_type", "通知类型列表"),
    (8, "通知状态", "sys_notice_status", "通知状态列表"),
    (9, "操作类型", "sys_oper_type", "操作类型列表"),
    (10, "系统状态", "sys_common_status", "登录状态列表"),
    (11, "授权类型", "sys_grant_type", "认证授权类型"),
    (12, "设备类型", "sys_device_type", "客户端设备类型"),
]

# (dict_code, dict_sort, dict_label, dict_value, dict_type, css_class, list_class, is_default,
#  remark)
#
# sys_oper_type 的键值是 sys_oper_log.business_type 落库的那个整数（见 modules/operlog/
# constants.py 的 BUSINESS_TYPE_CODES）。其中 8（生成代码）本项目不产，留着是为了和 RuoYi
# 的字典对齐，接管它的存量日志时那一列照样翻译得出来。
_DATA = [
    (1, 1, "男", "0", "sys_user_sex", "", "", "Y", "性别男"),
    (2, 2, "女", "1", "sys_user_sex", "", "", "N", "性别女"),
    (3, 3, "未知", "2", "sys_user_sex", "", "", "N", "性别未知"),
    (4, 1, "显示", "0", "sys_show_hide", "", "primary", "Y", "显示菜单"),
    (5, 2, "隐藏", "1", "sys_show_hide", "", "danger", "N", "隐藏菜单"),
    (6, 1, "正常", "0", "sys_normal_disable", "", "primary", "Y", "正常状态"),
    (7, 2, "停用", "1", "sys_normal_disable", "", "danger", "N", "停用状态"),
    (12, 1, "是", "Y", "sys_yes_no", "", "primary", "Y", "系统默认是"),
    (13, 2, "否", "N", "sys_yes_no", "", "danger", "N", "系统默认否"),
    (14, 1, "通知", "1", "sys_notice_type", "", "warning", "Y", "通知"),
    (15, 2, "公告", "2", "sys_notice_type", "", "success", "N", "公告"),
    (16, 1, "正常", "0", "sys_notice_status", "", "primary", "Y", "正常状态"),
    (17, 2, "关闭", "1", "sys_notice_status", "", "danger", "N", "关闭状态"),
    (18, 1, "新增", "1", "sys_oper_type", "", "info", "N", "新增操作"),
    (19, 2, "修改", "2", "sys_oper_type", "", "info", "N", "修改操作"),
    (20, 3, "删除", "3", "sys_oper_type", "", "danger", "N", "删除操作"),
    (21, 4, "授权", "4", "sys_oper_type", "", "primary", "N", "授权操作"),
    (22, 5, "导出", "5", "sys_oper_type", "", "warning", "N", "导出操作"),
    (23, 6, "导入", "6", "sys_oper_type", "", "warning", "N", "导入操作"),
    (24, 7, "强退", "7", "sys_oper_type", "", "danger", "N", "强退操作"),
    (25, 8, "生成代码", "8", "sys_oper_type", "", "warning", "N", "生成操作"),
    (26, 9, "清空数据", "9", "sys_oper_type", "", "danger", "N", "清空操作"),
    (27, 1, "成功", "0", "sys_common_status", "", "primary", "N", "正常状态"),
    (28, 2, "失败", "1", "sys_common_status", "", "danger", "N", "停用状态"),
    (29, 99, "其他", "0", "sys_oper_type", "", "info", "N", "其他操作"),
    (30, 0, "密码认证", "password", "sys_grant_type", "el-check-tag", "default", "N", "密码认证"),
    (31, 0, "短信认证", "sms", "sys_grant_type", "el-check-tag", "default", "N", "短信认证"),
    (32, 0, "邮件认证", "email", "sys_grant_type", "el-check-tag", "default", "N", "邮件认证"),
    (33, 0, "小程序认证", "xcx", "sys_grant_type", "el-check-tag", "default", "N", "小程序认证"),
    (
        34,
        0,
        "三方登录认证",
        "social",
        "sys_grant_type",
        "el-check-tag",
        "default",
        "N",
        "三方登录认证",
    ),
    (35, 0, "PC", "pc", "sys_device_type", "", "default", "N", "PC"),
    (36, 0, "安卓", "android", "sys_device_type", "", "default", "N", "安卓"),
    (37, 0, "iOS", "ios", "sys_device_type", "", "default", "N", "iOS"),
    (38, 0, "小程序", "xcx", "sys_device_type", "", "default", "N", "小程序"),
]


def upgrade() -> None:
    op.bulk_insert(
        sys_dict_type,
        [
            {
                "dict_id": dict_id,
                "tenant_id": DEFAULT_TENANT_ID,
                "dict_name": dict_name,
                "dict_type": dict_type,
                "create_dept": ADMIN_DEPT_ID,
                "create_by": SUPER_ADMIN_ID,
                "remark": remark,
            }
            for dict_id, dict_name, dict_type, remark in _TYPES
        ],
    )
    op.bulk_insert(
        sys_dict_data,
        [
            {
                "dict_code": dict_code,
                "tenant_id": DEFAULT_TENANT_ID,
                "dict_sort": dict_sort,
                "dict_label": dict_label,
                "dict_value": dict_value,
                "dict_type": dict_type,
                "css_class": css_class,
                "list_class": list_class,
                "is_default": is_default,
                "create_dept": ADMIN_DEPT_ID,
                "create_by": SUPER_ADMIN_ID,
                "remark": remark,
            }
            for (
                dict_code,
                dict_sort,
                dict_label,
                dict_value,
                dict_type,
                css_class,
                list_class,
                is_default,
                remark,
            ) in _DATA
        ],
    )


def downgrade() -> None:
    op.execute(
        sys_dict_data.delete().where(
            sa.and_(
                sys_dict_data.c.tenant_id == DEFAULT_TENANT_ID,
                sys_dict_data.c.dict_code.in_([row[0] for row in _DATA]),
            )
        )
    )
    op.execute(
        sys_dict_type.delete().where(
            sa.and_(
                sys_dict_type.c.tenant_id == DEFAULT_TENANT_ID,
                sys_dict_type.c.dict_id.in_([row[0] for row in _TYPES]),
            )
        )
    )
