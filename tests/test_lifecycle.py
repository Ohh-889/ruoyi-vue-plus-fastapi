"""lifespan 里那些"配了才装"的资源，装没装上只有真跑一遍才知道。"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.infra.ipregion import UNKNOWN_ADDRESS, get_ip_region
from app.main import app
from tests.infra.ipregion.xdb_file import write_v4_xdb

SHENZHEN = ("1.2.0.0", "1.2.255.255", "中国|0|广东省|深圳市|电信")


@pytest.fixture
def override_settings(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """改 lifespan 看到的那份配置。

    改环境变量没用：`get_settings` 带缓存，而且 lifespan 在 import 时就把它绑进自己的
    命名空间了。
    """

    def apply(**overrides: object) -> None:
        settings = get_settings().model_copy(update=overrides)
        monkeypatch.setattr("app.lifecycle.get_settings", lambda: settings)

    return apply


def test_the_ip_library_is_installed_when_a_path_is_configured(
    tmp_path: Path, override_settings: Callable[..., None]
) -> None:
    """漏了这一步的症状是归属地永远"未知"，而地址库自己的测试全绿。"""
    xdb = write_v4_xdb(tmp_path / "ip2region_v4.xdb", [SHENZHEN])
    override_settings(ip_region_v4_xdb_path=str(xdb))

    with TestClient(app):
        assert get_ip_region().locate("1.2.3.4") == "中国 广东省 深圳市 电信"

    # 退出时单例和映射一起撤掉，否则下一次 lifespan 用的还是上一份库
    assert get_ip_region().locate("1.2.3.4") == UNKNOWN_ADDRESS


def test_without_a_path_the_bundled_library_is_used(
    override_settings: Callable[..., None],
) -> None:
    """默认配置下就该有归属地：库跟着仓库走，部署方不用配任何东西。"""
    override_settings(ip_region_v4_xdb_path="", ip_region_v6_xdb_path="")

    with TestClient(app):
        assert get_ip_region().locate("114.114.114.114") == "中国 江苏省 南京市"
