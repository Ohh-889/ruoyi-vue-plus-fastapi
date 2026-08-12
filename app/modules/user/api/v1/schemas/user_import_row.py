"""导入文件的一行，也是导入模板的表头来源。

校验规则和新增用户的请求体保持一致（长度、邮箱和手机号格式），两边分叉会出现"页面上建不了、
导入进得去"的账号。

性别和状态收的是字典文案（男 / 女、正常 / 停用），在校验阶段就翻回值：翻不出来的当场变成
这一行的错误，带着行号和列名回给用户。读完再转换的话，那一步的失败落在批次外面，行号和
"这一行没进去"的结论都得自己再拼一遍。

部门、角色、岗位不在这里。它们要按名字反查 id，重名的部门到底进哪一个没有确定答案，
静默挑一个比导不进去更糟。导完在页面上分配。
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BaseModel, Field, ValidationInfo, field_validator

from app.core.emailaddr import normalize_email
from app.core.excel import Column
from app.modules.user.api.labels import UserLabels
from app.modules.user.constants import (
    EMAIL_MAX_LENGTH,
    EMAIL_PATTERN,
    NICKNAME_MAX_LENGTH,
    PHONE_MAX_LENGTH,
    PHONE_PATTERN,
    USERNAME_MAX_INPUT_LENGTH,
    USERNAME_MIN_INPUT_LENGTH,
    Sex,
)
from app.modules.user.service import UserDraft
from app.shared.enums import Status

# 校验上下文里放字典文案的键，由导入接口塞进去
LABELS_CONTEXT_KEY = "user_labels"


class UserImportRow(BaseModel):
    """导入的一行。"""

    username: Annotated[
        str,
        Column("登录名称"),
        Field(min_length=USERNAME_MIN_INPUT_LENGTH, max_length=USERNAME_MAX_INPUT_LENGTH),
    ]
    nickname: Annotated[
        str, Column("用户名称"), Field(min_length=1, max_length=NICKNAME_MAX_LENGTH)
    ]
    email: Annotated[
        str | None,
        Column("用户邮箱", width=24),
        Field(pattern=EMAIL_PATTERN, max_length=EMAIL_MAX_LENGTH),
    ] = None
    phone: Annotated[
        str | None,
        Column("手机号码", width=14),
        Field(pattern=PHONE_PATTERN, max_length=PHONE_MAX_LENGTH),
    ] = None
    sex: Annotated[Sex, Column("用户性别", width=10)] = Sex.UNKNOWN
    status: Annotated[Status, Column("帐号状态", width=10)] = Status.NORMAL

    # 和新增用户的请求体走同一份规范化。表格里手打的地址大小写最乱，而查重和唯一索引都按
    # 规范化之后的值算：这里漏掉的话，同一个邮箱在文件里写两种大小写就能各建一个账号。
    _normalized_email = field_validator("email", mode="before")(normalize_email)

    @field_validator("sex", mode="before")
    @classmethod
    def _sex_from_label(cls, value: Any, info: ValidationInfo) -> Any:
        if value is None:
            return Sex.UNKNOWN
        return _translated(str(value), _labels(info).sex.value, set(Sex))

    @field_validator("status", mode="before")
    @classmethod
    def _status_from_label(cls, value: Any, info: ValidationInfo) -> Any:
        if value is None:
            return Status.NORMAL
        return _translated(str(value), _labels(info).status.value, set(Status))

    def to_draft(self) -> UserDraft:
        """转成建号入参。

        不带密码，建出来的账号密码列存哨兵值，谁都登不进去。导入不设初始密码是刻意的：
        一份所有新账号共用的初始密码，配上一份带着全部账号名的导入表，等于把这批账号一起
        交出去。导完走重置密码或者忘记密码。
        """
        return UserDraft(
            username=self.username,
            nickname=self.nickname,
            email=self.email,
            phone=self.phone,
            sex=self.sex,
            status=self.status,
        )


def _labels(info: ValidationInfo) -> UserLabels:
    context = info.context
    if not isinstance(context, dict) or LABELS_CONTEXT_KEY not in context:
        raise RuntimeError("解析导入文件时必须把字典文案放进校验 context")
    return context[LABELS_CONTEXT_KEY]


def _translated(text: str, translate: Any, allowed: set[str]) -> str:
    """把字典文案翻回值，翻不出有效取值就报这一行的错。

    翻不出来的原样带回去再判一次，是为了认老系统导出的原始值（0 / 1）：那些值在字典的
    文案表里找不到，但它们本来就是对的。

    不带列名，列名由读取层按表头拼在前面。
    """
    value = translate(text)
    if value not in allowed:
        raise ValueError(f"不是有效取值：{text}")
    return value
