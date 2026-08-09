"""声明过的权限码要能从路由表上扫出来。

这是权限码对账（代码 ↔ `sys_menu.perms`）的前提。对账脚本还没写，但扫描这一步先锁住：
FastAPI 0.140 起 `include_router` 是惰性的，`app.routes` 里躺着的是 `_IncludedRouter`，
不递归的话一条都取不到——而那种失败是静默的，扫出 0 条和"全都对上了"看起来一模一样。

升级 FastAPI 把这个内部结构换掉时，这里会当场红掉。
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from fastapi.routing import APIRoute

from app.main import app
from app.modules.auth.dependencies import PERM_CODES_ATTR, ROLE_KEYS_ATTR
from app.modules.post.constants import PostPerm


def walk(routes: list[Any]) -> Iterator[APIRoute]:
    """展开惰性挂载的子路由，拿到全部 APIRoute。"""
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        elif (inner := getattr(route, "original_router", None)) is not None:
            yield from walk(inner.routes)


def declared_codes() -> dict[str, list[str]]:
    """全站每条接口声明的权限码和角色标识，key 是 `方法 路径`。"""
    found: dict[str, list[str]] = {}
    for route in walk(app.routes):
        codes = [
            code
            for dep in route.dependant.dependencies
            for code in (
                *getattr(dep.call, PERM_CODES_ATTR, ()),
                *getattr(dep.call, ROLE_KEYS_ATTR, ()),
            )
        ]
        if codes:
            found[f"{sorted(route.methods)[0]} {route.path}"] = codes
    return found


def test_the_lazy_routers_still_expand_into_real_routes() -> None:
    """递归本身有没有效。直接遍历 app.routes 会拿到 0 条，那是这条测试要防的。"""
    assert len(list(walk(app.routes))) > 100


def test_every_code_a_route_declares_can_be_read_back() -> None:
    codes = declared_codes()

    assert codes["GET /system/post/list"] == [PostPerm.LIST]
    assert codes["POST /system/post"] == [PostPerm.ADD]


def test_the_scan_covers_the_whole_pilot_module() -> None:
    """迁一个模块就该扫出它全部接口。少一条说明有端点漏挂了权限。"""
    post_routes = {path for path in declared_codes() if "/system/post" in path}

    assert len(post_routes) == 8
