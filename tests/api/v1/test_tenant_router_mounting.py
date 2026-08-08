"""租户管理只在多租户部署下挂载。

对应 RuoYi 那个 `@ConditionalOnProperty(value = "tenant.enable", havingValue = "true")`。
单租户部署里所有数据都在默认租户下，摆出一套建租户、切租户的接口会让人以为隔离已经生效了。

判断在 import 期就跑完，所以这里连模块一起重新载入，而不是改完开关去查已经建好的那个 app。
"""

from __future__ import annotations

import importlib
from collections.abc import Iterator

import pytest
from fastapi import FastAPI

import app.api.v1.router as v1_router
from app.config import get_settings

TENANT_PREFIX = "/system/tenant"


def tenant_paths(enabled: bool, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """重新载入之后，对外的接口清单里有哪几条是租户管理的。

    看 OpenAPI 而不是 `router.routes`：include 进来的子路由是惰性展开的，那个列表里躺的是
    标记对象，路径要到生成文档时才拼出来。而"对外有没有这条接口"问的本来就是文档这一层。
    """
    monkeypatch.setenv("TENANT_ENABLED", "true" if enabled else "false")
    get_settings.cache_clear()
    reloaded = importlib.reload(v1_router)

    built = FastAPI()
    built.include_router(reloaded.router)
    return sorted(path for path in built.openapi()["paths"] if path.startswith(TENANT_PREFIX))


@pytest.fixture(autouse=True)
def restore_router() -> Iterator[None]:
    yield

    # 模块是全进程共享的，重新载入之后要按真实配置再载一遍，否则后面的用例拿到的是被这里
    # 改过的那一份路由表。
    get_settings.cache_clear()
    importlib.reload(v1_router)


def test_multi_tenant_deployments_expose_tenant_management(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert f"{TENANT_PREFIX}/list" in tenant_paths(enabled=True, monkeypatch=monkeypatch)


def test_single_tenant_deployments_expose_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    assert tenant_paths(enabled=False, monkeypatch=monkeypatch) == []
