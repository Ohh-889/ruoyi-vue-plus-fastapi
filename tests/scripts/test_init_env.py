"""从发布模板初始化配置，不读取开发者已有的 .env 或测试进程注入的私钥。"""

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from app.core.crypto import load_private_key, load_public_key
from scripts.init_env import init_env


def test_new_checkout_can_start_and_export_the_matching_public_key(tmp_path: Path) -> None:
    """子进程走真实导入与 lifespan，隔离 conftest 预先生成的密钥。"""
    root = Path(__file__).resolve().parents[2]
    shutil.copy(root / ".env.example", tmp_path)
    env = {"PYTHONPATH": str(root), "PATH": os.environ["PATH"]}
    subprocess.run([sys.executable, "-m", "scripts.init_env"], cwd=tmp_path, env=env, check=True)

    result = subprocess.run(
        [sys.executable, "-m", "scripts.init_env", "--public-key"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        check=True,
    )
    public = load_public_key(result.stdout.decode())
    source = tmp_path / ".env"
    values = dict(
        line.split("=", 1) for line in source.read_text().splitlines() if line[:1].isupper()
    )
    private = load_private_key(values["API_CRYPTO_PRIVATE_KEY"])

    assert public.public_numbers() == private.public_key().public_numbers()
    assert values["MYSQL_ROOT_PASSWORD"] and values["MINIO_ROOT_PASSWORD"]
    assert values["MYSQL_ROOT_PASSWORD"] != values["MINIO_ROOT_PASSWORD"]
    assert values["USER_IMPORT_DEFAULT_PASSWORD"] == ""
    if os.name == "posix":
        assert stat.S_IMODE(source.stat().st_mode) == 0o600

    subprocess.run(
        [
            sys.executable,
            "-c",
            """
from fastapi.testclient import TestClient
from app.config import get_settings
from app.main import app

with TestClient(app) as client:
    assert client.get(get_settings().api_prefix + '/v1/health').json()['code'] == '0000'
    assert client.get('/openapi.json').is_success
""",
        ],
        cwd=tmp_path,
        env=env,
        check=True,
    )


def test_existing_config_is_never_replaced(tmp_path: Path) -> None:
    shutil.copy(Path(".env.example"), tmp_path)
    existing = tmp_path / ".env"
    existing.write_text("APP_NAME=existing\n")

    with pytest.raises(FileExistsError):
        init_env(tmp_path)

    assert existing.read_text() == "APP_NAME=existing\n"
