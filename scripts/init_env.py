"""首次运行时生成本地配置。只新建 .env，重复执行不会轮换现有密钥。"""

import argparse
import os
import secrets
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


def init_env(directory: Path) -> None:
    """以独占方式创建本地配置，私钥不经过命令行、标准输出或临时文件。"""
    template = (directory / ".env.example").read_text(encoding="utf-8")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    values = {
        "API_CRYPTO_PRIVATE_KEY": pem.decode("ascii").replace("\n", r"\n"),
        "MYSQL_ROOT_PASSWORD": secrets.token_hex(24),
        "MINIO_ROOT_PASSWORD": secrets.token_hex(24),
    }
    lines = template.splitlines()
    for name, value in values.items():
        if lines.count(f"{name}=") != 1:
            raise ValueError(f".env.example 应包含唯一的空配置项 {name}")
        lines[lines.index(f"{name}=")] = f"{name}={value}"

    fd = os.open(directory / ".env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as output:
        output.write("\n".join(lines) + "\n")


def main() -> None:
    """从项目根目录初始化环境，或导出客户端加密请求所需的公钥。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-key", action="store_true", help="只输出请求加密公钥")
    args = parser.parse_args()
    if args.public_key:
        from app.config import get_settings
        from app.core.crypto import load_private_key

        pem = get_settings().api_crypto_private_key
        if not pem:
            parser.error("请先生成 .env 或设置 API_CRYPTO_PRIVATE_KEY")
        public_key = load_private_key(pem).public_key()
        sys.stdout.buffer.write(
            public_key.public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            )
        )
        return

    try:
        init_env(Path.cwd())
    except FileExistsError:
        parser.error(".env 已存在，未覆盖。请在现有配置中核对数据库、Redis 和密钥。")
    print("已生成 .env，仅供本机使用。请勿提交或分发该文件。")


if __name__ == "__main__":
    main()
