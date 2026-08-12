"""用户表。

只有表结构和长在结构上的规则，密码怎么算、查询怎么过滤都不在这一层。

账号唯一性是 (tenant_id, username)，跨租户可以重名，租户内不行。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.infra.db import Base, TenantBase
from app.infra.db.mixins import SoftDeleteMixin
from app.modules.user.constants import (
    ARCHIVED_NAME_SEPARATOR,
    EMAIL_MAX_LENGTH,
    PHONE_COLUMN_LENGTH,
    SUPER_ADMIN_ID,
    USER_TYPE_SYSTEM,
    USERNAME_MAX_LENGTH,
    Sex,
)
from app.modules.user.exceptions import UserDisabled
from app.shared.enums import Status

# 空串默认值要写成 text("''")。直接给 Python 的 ""，autogenerate 每次都会拿它和数据库报回来
# 的 '' 比，判定不一致，生成一条改默认值的空迁移。
_EMPTY = text("''")


class User(SoftDeleteMixin, TenantBase):
    __tablename__ = "sys_user"
    # dict 形式的表级参数必须是元组的最后一个元素。
    __table_args__ = (
        UniqueConstraint("tenant_id", "username", name="uq_sys_user_tenant_id_username"),
        # 邮箱是一条登录方式，重复了就没法确定登进哪个账号。没绑邮箱的存 NULL，多行 NULL 在
        # 唯一性上互不冲突，所以这个约束只约束真填了的那些行。
        UniqueConstraint("tenant_id", "email", name="uq_sys_user_tenant_id_email"),
        # 手机号同理，短信验证码登录认的就是它。RuoYi 的表结构上没有这条。
        UniqueConstraint("tenant_id", "phonenumber", name="uq_sys_user_tenant_id_phonenumber"),
        # 列表查询的固定条件就是这两个。del_flag 单独建索引没用（只有两个值），挂在
        # tenant_id 后面才有意义；最左前缀顺带覆盖了"只按租户查"。
        Index("ix_sys_user_tenant_id_del_flag", "tenant_id", "del_flag"),
        {"comment": "用户信息表"},
    )

    # 列名沿用 RuoYi 的 user_id，导存量数据和现成的 .sql 脚本都认它。属性名叫 id。
    # BigInteger 是为了装得下 RuoYi 那边雪花生成的 19 位 id。
    # sqlite 上换回 INTEGER，只有 INTEGER PRIMARY KEY 才是 rowid 别名，BIGINT 不自增。
    id: Mapped[int] = mapped_column(
        "user_id",
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="用户ID",
    )
    # sys_dept 还没建，先留可空列不加外键。
    dept_id: Mapped[int | None] = mapped_column(BigInteger, comment="部门ID")
    username: Mapped[str] = mapped_column(String(USERNAME_MAX_LENGTH), comment="用户账号")
    nickname: Mapped[str] = mapped_column(
        String(64), default="", server_default=_EMPTY, comment="用户昵称"
    )
    user_type: Mapped[str] = mapped_column(
        String(10),
        default=USER_TYPE_SYSTEM,
        server_default=USER_TYPE_SYSTEM,
        comment="用户类型（sys_user系统用户）",
    )
    # 两列没填都留 NULL，不是 RuoYi DDL 里的空串。除了"查没填的用户要写两个条件"，空串还会
    # 撞上唯一约束：两个人都没填邮箱，第二行就插不进去。落库前的归一在 core/emailaddr.py。
    email: Mapped[str | None] = mapped_column(String(EMAIL_MAX_LENGTH), comment="用户邮箱")
    phonenumber: Mapped[str | None] = mapped_column(String(PHONE_COLUMN_LENGTH), comment="手机号码")
    # 默认"未知"，RuoYi DDL 里默认的是"男"。没填过就算成男性会一路错进统计报表。
    sex: Mapped[str] = mapped_column(
        String(1),
        default=Sex.UNKNOWN,
        server_default=Sex.UNKNOWN.value,
        comment="用户性别（0男 1女 2未知）",
    )
    avatar: Mapped[int | None] = mapped_column(BigInteger, comment="头像文件ID")
    # 存哈希，绝不存明文。空串表示还没设过密码，此时 verify_password 返回 False。
    # 100 跟 RuoYi 一致，bcrypt 哈希固定 60 字符，够放。
    password: Mapped[str] = mapped_column(
        String(100), default="", server_default=_EMPTY, comment="密码哈希"
    )
    status: Mapped[str] = mapped_column(
        String(1),
        default=Status.NORMAL,
        server_default=Status.NORMAL.value,
        comment="账号状态（0正常 1停用）",
    )
    # 128 而不是 IPv6 上限的 45，前面挂了代理时这里记的往往是一串转发链。
    login_ip: Mapped[str | None] = mapped_column(String(128), comment="最后登录IP")
    login_date: Mapped[datetime | None] = mapped_column(comment="最后登录时间")
    remark: Mapped[str | None] = mapped_column(String(500), comment="备注")

    @property
    def is_super_admin(self) -> bool:
        """是不是全局超级管理员。

        只看 id，不查角色，不能拿它做接口鉴权。用在"不许删掉超管账号"这类地方。
        """
        return self.id == SUPER_ADMIN_ID

    def ensure_can_login(self) -> None:
        """非正常状态一律拒。传进来的应该是从库里查出来的行。

        密码登录、短信登录、扫码都要过这一道，漏掉一个就是一条绕过停用的路。

        default= 只在 INSERT 时生效，没落库的 User() 读到的 status 是 None，会被判成停用。
        """
        if self.status != Status.NORMAL:
            raise UserDisabled(self.username)

    def mark_deleted(self) -> None:
        """标记删除，同时把账号名、邮箱、手机号归档成 `原值#<id>`。调用前这一行必须已经落库。

        不归档的话这三个值永久占着各自的唯一索引，删掉 alice 之后再建一个 alice 会撞 1062，
        而冲突的那行业务查询看不见。MySQL 没有部分唯一索引，绕不过去。

        归档后的邮箱不再是个能收信的地址，手机号也不再是个能收短信的号码，这是可以的：
        已删除的行不参与任何按邮箱或号码的查询，这两列在它身上只剩"占位"一个作用，留着原值
        是为了追溯时还认得出人。手机号的列宽因此比 11 位宽（`PHONE_COLUMN_LENGTH`）。

        归档值靠 id 保证不重复，账号名那份还额外要求注册时禁掉了 ARCHIVED_NAME_SEPARATOR。
        """
        super().mark_deleted()
        suffix = f"{ARCHIVED_NAME_SEPARATOR}{self.id}"
        self.username = _archived(self.username, suffix, USERNAME_MAX_LENGTH)
        if self.email is not None:
            self.email = _archived(self.email, suffix, EMAIL_MAX_LENGTH)
        if self.phonenumber is not None:
            self.phonenumber = _archived(self.phonenumber, suffix, PHONE_COLUMN_LENGTH)


class UserPost(Base):
    """用户和岗位的关联。"""

    __tablename__ = "sys_user_post"
    __table_args__ = ({"comment": "用户与岗位关联表"},)

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="用户ID")
    post_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="岗位ID")


class UserRole(Base):
    """用户和角色的关联。"""

    __tablename__ = "sys_user_role"
    __table_args__ = ({"comment": "用户和角色关联表"},)

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="用户ID")
    role_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="角色ID")


def _archived(value: str, suffix: str, max_length: int) -> str:
    """给归档值截出位置。截掉的是原值那头，后缀必须完整留下，否则两行归档值可能撞上。"""
    return value[: max_length - len(suffix)] + suffix
