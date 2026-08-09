"""装配清单的完整性。

`tests/test_conventions.py` 卡的是"模块有没有 manifest.py"；这里卡的是下一层：**有了清单，
里面填全了没有**。两条漏掉的症状都很安静：

- 路由没填进 manifest → 那个模块的接口全部 404。
- 异常映射没填进 manifest → 领域异常掉进兜底分支按 500 返回，而模块自己的测试全绿，
  它们直接断言异常类型，根本不经过 HTTP。

扫源码找"定义了什么"，再比对"装配拿到了什么"。填了但故意不装配不属于现在的情况，真出现了
再在这里开口子并写清原因，不要默默从 manifest 里省掉。
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

from app.api.error_mappings import all_error_mappings
from app.api.manifests import all_manifests

_ROOT = Path(__file__).resolve().parents[2]
_APP = _ROOT / "app"
_MODULES = _APP / "modules"

# 目录、汇总函数、注册调用点都会提到这些名字，但都不定义它们。
_SKIP_FILES = frozenset({"error_mappings.py", "bootstrap.py", "manifest.py"})


def _dotted(path: Path) -> str:
    return path.relative_to(_ROOT).with_suffix("").as_posix().replace("/", ".")


def _defined_mappings() -> list[tuple[str, str]]:
    """扫出所有模块级的 `*_ERROR_MAPPINGS` 赋值，返回 (模块路径, 变量名)。

    用 AST 而不是 import 全家再翻 `__dict__`：`from ... import X` 会让 X 在导入方也是一个
    模块级名字，那样每张表都会被数出好几遍，而且分不清哪个才是定义处。

    `app/core/exceptions.py` 里的 `ERROR_MAPPINGS` 是被填的那张总表，不带前缀，天然落在
    后缀判断之外。
    """
    found: list[tuple[str, str]] = []
    for path in sorted(_APP.rglob("*.py")):
        if path.name in _SKIP_FILES:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in tree.body:  # 只看模块级，函数里的局部变量不算
            targets = (
                node.targets
                if isinstance(node, ast.Assign)
                else [node.target]
                if isinstance(node, ast.AnnAssign)
                else []
            )
            for target in targets:
                if isinstance(target, ast.Name) and target.id.endswith("_ERROR_MAPPINGS"):
                    found.append((_dotted(path), target.id))
    return found


def _modules_with_routes() -> list[str]:
    """有 api/v1/routes（文件或包）的模块，它们都该在 manifest 里填 v1_router。"""
    found: list[str] = []
    for module in sorted(_MODULES.iterdir()):
        if not (module / "__init__.py").is_file():
            continue
        base = module / "api" / "v1" / "routes"
        if base.with_suffix(".py").is_file() or (base / "__init__.py").is_file():
            found.append(module.name)
    return found


_DEFINED_MAPPINGS = _defined_mappings()
_ROUTED_MODULES = _modules_with_routes()


def test_the_scans_find_something() -> None:
    """扫描写错时，下面两条会变成零个用例，安静地通过。"""
    assert len(_DEFINED_MAPPINGS) >= 20
    assert len(_ROUTED_MODULES) >= 15


@pytest.mark.parametrize(
    ("module", "name"),
    [pytest.param(m, n, id=f"{m}:{n}") for m, n in _DEFINED_MAPPINGS],
)
def test_every_defined_mapping_is_registered(module: str, name: str) -> None:
    mappings = getattr(importlib.import_module(module), name)
    # 比身份而不是相等：两个模块各自定义了内容恰好相同的表时，相等会让漏掉的那个蒙混过关。
    assert any(mappings is registered for registered in all_error_mappings()), (
        f"{module}.{name} 没有进入装配：业务模块填进自己的 manifest.py，"
        " 横切设施填进 app/api/error_mappings.py 的 INFRA_ERROR_MAPPINGS。"
        " 不登记的话这些领域异常会按 500 返回。"
    )


@pytest.mark.parametrize("module", _ROUTED_MODULES)
def test_every_module_with_routes_declares_it(module: str) -> None:
    manifest = next((m for m in all_manifests() if m.name == module), None)

    assert manifest is not None, (
        f"app/modules/{module}/ 有 api/v1/routes 但没被组装根发现，检查 manifest.py。"
    )
    assert manifest.v1_router is not None, (
        f"app/modules/{module}/manifest.py 没填 v1_router，而这个模块有 api/v1/routes，"
        " 它的接口会全部 404。"
    )

    # 比身份，不是只看填没填：抄 manifest 时忘了改 import 路径的话，填的是别人的 router，
    # 症状是本模块接口全 404 而对方挂两遍 —— 从"404"反查到"manifest 抄错了"要多绕一层。
    expected = importlib.import_module(f"app.modules.{module}.api.v1.routes").router
    assert manifest.v1_router is expected, (
        f"app/modules/{module}/manifest.py 里的 v1_router 不是本模块 api/v1/routes 的那个，"
        " 多半是抄别的 manifest 时忘了改 import 路径。"
    )
