"""模块装配清单的类型。

每个有行为的业务模块在自己的 `manifest.py` 里摆一个 `MANIFEST`，声明它往应用上挂什么；
组装根（`app/api/manifests.py`）扫出来统一消费。加一个模块因此只改模块自己这一个文件，不用
再去动 `app/api/v1/router.py` 和异常映射目录两处。

**模块之间不许互相 import manifest。** manifest 握着 router，指向的正是对方的 api/ 私有面，
所以这条由 import-linter 的"模块之间不许 import 对方的 api/"兜住 —— 谁从 `dependencies.py`
去够别人的 manifest，契约会当场炸并打出完整的 import 链路。这里不重复写禁令，只说明为什么
不需要写。

这个文件只定类型，不 import 任何业务模块。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from fastapi import APIRouter

from app.config import Settings
from app.core.exceptions import ErrorMapping


def _always(settings: Settings) -> bool:
    return True


@dataclass(frozen=True, slots=True)
class ModuleManifest:
    """一个业务模块向应用贡献的东西。除 `name` 外都可选，没有的就不填。"""

    # 模块名，和 app/modules/ 下的目录名一致。用来排序，以及报错时指名道姓。
    name: str

    # 挂进 /api/v1 的路由。没有对外接口的模块不填 —— emailcode、message、permission、
    # smscode 都属于这类：它们只被别的模块调用，自己不暴露 HTTP 面。
    #
    # 出 v2 时加一个 v2_router 字段，而不是把这里改成按版本号索引的字典：现在只有一个版本，
    # 提前泛化是替一个不存在的需求付账，而且字段名写死了才 grep 得到。
    v1_router: APIRouter | None = None

    # 领域异常 → HTTP 响应的映射，由 app/core/exceptions.py 的 register_error_mappings 消费。
    error_mappings: Mapping[type[Exception], ErrorMapping] | None = None

    # 路由的挂载条件，默认无条件挂。
    #
    # 只门控 `v1_router`，**不**门控 `error_mappings`：两者的开关语义不一样。租户管理的接口
    # 在单租户部署下不该存在（摆出来会让人以为隔离已经生效了），但租户的领域异常仍然可能从
    # 别的代码路径抛出来，映射一旦不登记就掉回 500。
    router_enabled: Callable[[Settings], bool] = _always
