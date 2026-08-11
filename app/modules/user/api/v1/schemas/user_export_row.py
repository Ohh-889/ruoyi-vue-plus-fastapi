"""导出文件的一行，字段顺序就是列顺序。

表头文案沿用 RuoYi SysUserExportVo，从那边导出的文件不用改表头就能传进来。

这些表头是契约：用户手上填好的文件按它匹配列，改一个字那些文件全部报缺列。所以它跟着接口
版本走，出 v2 时另建一份，v1 的表头不动。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel

from app.core.excel import Column
from app.core.sensitive import Sensitive, Strategy
from app.modules.user.api.labels import UserLabels
from app.modules.user.constants import UserPerm
from app.modules.user.listing import UserListItem

_DATE_FORMAT = "yyyy-mm-dd hh:mm:ss"


class UserExportRow(BaseModel):
    """导出的一行。

    不带密码、不带租户号：导出文件会被下载、转发、留在别人的电脑上，里面只应该有列表页
    已经显示的东西。
    """

    user_id: Annotated[int, Column("用户序号", width=10)]
    username: Annotated[str, Column("登录名称")]
    nickname: Annotated[str, Column("用户名称")]
    dept_name: Annotated[str, Column("部门名称")]
    email: Annotated[
        str | None, Column("用户邮箱", width=24), Sensitive(Strategy.EMAIL, perms=[UserPerm.EDIT])
    ]
    phone: Annotated[
        str | None, Column("手机号码", width=14), Sensitive(Strategy.PHONE, perms=[UserPerm.EDIT])
    ]
    sex: Annotated[str, Column("用户性别", width=10)]
    status: Annotated[str, Column("帐号状态", width=10)]
    login_ip: Annotated[str | None, Column("最后登录IP", width=16)]
    login_date: Annotated[datetime | None, Column("最后登录时间", fmt=_DATE_FORMAT)]
    created_at: Annotated[datetime | None, Column("创建时间", fmt=_DATE_FORMAT)]

    @classmethod
    def from_item(cls, item: UserListItem, labels: UserLabels) -> UserExportRow:
        return cls(
            user_id=item.id,
            username=item.username,
            nickname=item.nickname,
            dept_name=item.dept_name,
            email=item.email,
            phone=item.phone,
            sex=labels.sex.label(item.sex),
            status=labels.status.label(item.status),
            login_ip=item.login_ip,
            login_date=item.login_date,
            created_at=item.created_at,
        )
