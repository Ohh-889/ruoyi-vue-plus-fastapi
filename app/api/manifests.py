"""发现各业务模块的装配清单。

扫 `app/modules/*/manifest.py`，不维护模块名单 —— 名单只是把"会漏"这件事挪个位置。
代价是发现失败会静默（模块没写 manifest = 它什么都不贡献），所以这条由测试兜住：
`tests/test_conventions.py` 卡"有行为的模块必须有 manifest.py"，
`tests/api/test_manifests.py` 卡"定义了的路由和异常映射必须出现在某个 manifest 里"。

这里是组装根的一部分，穿进模块的 api/ 取 router 是它的职责，见 pyproject 里契约 2 的说明。
"""

from __future__ import annotations

import importlib
import importlib.util
import pkgutil
from functools import lru_cache

import app.modules
from app.modules.manifest import ModuleManifest

# 模块根上这个名字的文件就是清单，里面这个名字的变量就是内容。
_MANIFEST_MODULE = "manifest"
_MANIFEST_ATTR = "MANIFEST"


@lru_cache(maxsize=1)
def all_manifests() -> tuple[ModuleManifest, ...]:
    """按模块名字母序返回所有清单。

    缓存是因为组装根有两个消费方（挂路由的 `app/api/v1/router.py`、登记异常映射的
    `app/bootstrap.py`），两边拿到的必须是同一份 —— 尤其是同一批 router 对象。
    """
    found: list[ModuleManifest] = []
    for info in pkgutil.iter_modules(app.modules.__path__):
        if not info.ispkg:
            continue  # app/modules/manifest.py 自己：定类型的，不是某个模块的清单
        name = f"app.modules.{info.name}.{_MANIFEST_MODULE}"
        # 先查存在性再 import，不用 try/ModuleNotFoundError 兜：那样清单自己 import 错了
        # 东西（打错的模块名）也会被当成"这个模块没有清单"咽掉，然后整个模块静默消失。
        if importlib.util.find_spec(name) is None:
            continue  # 没有行为的占位模块（oss 只有表结构）本来就不该有清单
        found.append(getattr(importlib.import_module(name), _MANIFEST_ATTR))
    return tuple(sorted(found, key=lambda manifest: manifest.name))
