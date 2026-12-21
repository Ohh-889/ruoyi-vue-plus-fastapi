"""首次部署时激活预置超管。密码只从隐藏输入或标准输入读取，避免留在命令行历史里。"""

from __future__ import annotations

import argparse
import asyncio
import sys
import warnings
from getpass import GetPassWarning, getpass

from sqlalchemy import exists, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.logger import setup_logging
from app.core.security import MAX_PASSWORD_BYTES, hash_password
from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import close_engine, get_session_factory
from app.infra.db.dml import affected_rows
from app.infra.db.mixins import DelFlag
from app.modules.role.constants import SUPER_ADMIN_ROLE_ID
from app.modules.user.constants import PASSWORD_MAX_LENGTH, SUPER_ADMIN_ID
from app.modules.user.models import User, UserRole
from app.shared.enums import Status

# 迁移只给仍使用历史预置凭据的启用账号写入这个标记，手工停用和普通未设密账号都没有。
_PENDING = "!pending-admin-setup"
_MIN_LENGTH = 15


def _read_password(*, password_stdin: bool) -> str:
    if password_stdin:
        if sys.stdin.isatty():
            raise SystemExit("--password-stdin 仅接受管道或重定向，终端输入请省略此选项")
        return sys.stdin.readline(PASSWORD_MAX_LENGTH + 3).rstrip("\r\n")

    # 没有可用的终端时，getpass 会退回到明文回显。此时必须在读取前退出。
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        try:
            password = getpass(f"请输入初始化密码（{_MIN_LENGTH}–{PASSWORD_MAX_LENGTH} 个字符）: ")
            if password != getpass("请再次输入密码: "):
                raise SystemExit("两次输入的密码不一致")
        except (GetPassWarning, EOFError) as exc:
            raise SystemExit("无法安全读取密码，请使用交互终端或 --password-stdin") from exc
    return password


async def initialize_admin(session: AsyncSession, password: str) -> None:
    """一次性激活默认租户的超管。并发执行时只有第一个提交的密码生效。"""
    if not _MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        raise SystemExit(f"密码长度应为 {_MIN_LENGTH}–{PASSWORD_MAX_LENGTH} 个字符")
    if password != password.strip() or not password.isprintable():
        raise SystemExit("密码不能包含控制字符，首尾不能有空白")
    if len(password.encode()) > MAX_PASSWORD_BYTES:
        raise SystemExit(f"密码不能超过 {MAX_PASSWORD_BYTES} 个 UTF-8 字节")

    # 脚本不经 HTTP 的 lifespan，没有租户过滤器。所有前提放进同一条 UPDATE，避免并发覆盖。
    result = await session.execute(
        update(User)
        .where(
            User.tenant_id == DEFAULT_TENANT_ID,
            User.id == SUPER_ADMIN_ID,
            User.del_flag == DelFlag.EXISTS,
            User.status == Status.DISABLED,
            User.password == _PENDING,
            exists().where(
                UserRole.user_id == SUPER_ADMIN_ID, UserRole.role_id == SUPER_ADMIN_ROLE_ID
            ),
        )
        .values(password=hash_password(password), status=Status.NORMAL)
    )
    if affected_rows(result) != 1:
        raise SystemExit("没有待初始化的预置超管。请确认已完成迁移，此命令不能重置已有账号")
    await session.commit()


async def _main() -> None:
    parser = argparse.ArgumentParser(description="首次激活默认租户的预置超级管理员")
    parser.add_argument("--password-stdin", action="store_true", help="从标准输入读取一行密码")
    args = parser.parse_args()
    setup_logging(get_settings().model_copy(update={"database_echo": False}))
    password = _read_password(password_stdin=args.password_stdin)
    try:
        async with get_session_factory()() as session:
            await initialize_admin(session, password)
    finally:
        await close_engine()
    print("预置超级管理员初始化成功")


if __name__ == "__main__":
    asyncio.run(_main())
