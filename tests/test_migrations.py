"""迁移进程必须独立装载业务表，不能借用测试收集阶段导入的 ORM 模型。"""

import os
import subprocess
import sys

from app.infra.db import Base


def test_alembic_sees_every_application_table() -> None:
    """遗漏的表会被下一次 autogenerate 视为需要删除的表。"""
    # 离线模式执行真实的 env.py。SQL 含初始化数据，留在子进程内存里。
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
from io import StringIO
from alembic import command
from alembic.config import Config
from app.infra.db import Base

command.upgrade(Config("alembic.ini", output_buffer=StringIO()), "head", sql=True)
print(*sorted(Base.metadata.tables))
""",
        ],
        env={**os.environ, "DATABASE_URL": "mysql+asyncmy://localhost/skroc"},
        capture_output=True,
        check=True,
        text=True,
    )

    assert set(Base.metadata.tables) <= set(result.stdout.split())
