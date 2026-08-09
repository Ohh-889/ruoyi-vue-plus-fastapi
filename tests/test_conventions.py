"""业务模块的结构约束。

这三条规范里本来就写着"必须"，但一直只靠自觉，结果 README 漏了一个模块、装配文件跑到了
第三个位置。光写在文档里的禁令守不住 —— 依赖方向那几条已经交给 import-linter，剩下这些
是文件摆放问题，import-linter 看不见，所以在这里卡。

违反时不要往豁免名单里加一行，先读失败信息里那条规则为什么存在。
"""

from __future__ import annotations

from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_MODULES = _ROOT / "app" / "modules"
_TEST_MODULES = Path(__file__).resolve().parent / "modules"

# 装配只有这两个去处：别的模块也要拿的放模块根，只有本模块路由用的放 api/deps.py。
# 再深一层（api/v1/deps.py）意味着装配跟着契约版本走，但装配的是实现、不是契约，
# 出 v2 不会有第二份。
_ASSEMBLY_PATHS = frozenset({"dependencies.py", "api/deps.py"})

# 判断一个模块有没有"可测的行为"。只有表结构的占位模块（oss）不该被要求建空测试目录。
_BEHAVIOR_MARKERS = ("service.py", "service", "domain", "application", "api")


def _module_dirs() -> list[Path]:
    return sorted(
        path for path in _MODULES.iterdir() if path.is_dir() and (path / "__init__.py").is_file()
    )


def _has_behavior(module: Path) -> bool:
    return any((module / marker).exists() for marker in _BEHAVIOR_MARKERS)


_MODULE_DIRS = _module_dirs()
_MODULE_PARAMS = [pytest.param(path, id=path.name) for path in _MODULE_DIRS]


def test_modules_are_discovered() -> None:
    """上面那个 glob 写错时，下面三条会全部变成零个用例，安静地通过。"""
    assert len(_MODULE_DIRS) > 10


@pytest.mark.parametrize("module", _MODULE_PARAMS)
def test_every_module_documents_itself(module: Path) -> None:
    """接手的人要能一眼看到对外入口、业务规则在哪、哪些是临时实现。没有 README 的模块，
    这些只能靠通读代码复原。"""
    assert (module / "README.md").is_file(), (
        f"app/modules/{module.name}/README.md 缺失。"
        " 写清楚三件事：对外入口、业务规则在哪个文件、已知的临时实现和缺口。"
    )


@pytest.mark.parametrize("module", _MODULE_PARAMS)
def test_assembly_lives_in_one_of_two_places(module: Path) -> None:
    """装配散开之后，"这个 service 是怎么被构造出来的"就要靠全文搜索回答，而跨模块能不能
    拿到某个依赖也不再看得出来（api/ 是模块的私有面）。"""
    found = {
        path.relative_to(module).as_posix()
        for path in module.rglob("*.py")
        if path.name in {"deps.py", "dependencies.py"} and "__pycache__" not in path.parts
    }

    assert found <= _ASSEMBLY_PATHS, (
        f"app/modules/{module.name}/ 的装配放错了位置：{sorted(found - _ASSEMBLY_PATHS)}。"
        " 别的模块也要拿的放模块根 dependencies.py，只有本模块路由用的放 api/deps.py。"
    )


@pytest.mark.parametrize("module", _MODULE_PARAMS)
def test_modules_with_behavior_declare_a_manifest(module: Path) -> None:
    """组装根靠扫 `manifest.py` 发现模块，没写的模块就是静默地什么都不贡献 —— 路由不挂、
    异常映射不登记，而模块自己的测试照样全绿。这条把那个静默失败换成一次红。

    只有表结构、没有用例的占位模块不算：它本来就没有可贡献的东西。"""
    if not _has_behavior(module):
        return

    assert (module / "manifest.py").is_file(), (
        f"app/modules/{module.name}/manifest.py 缺失，这个模块的路由和异常映射不会被装配。"
        " 摆一个 MANIFEST = ModuleManifest(...)，见 app/modules/manifest.py。"
    )


@pytest.mark.parametrize("module", _MODULE_PARAMS)
def test_modules_with_behavior_have_a_mirrored_test_package(module: Path) -> None:
    """测试目录镜像源码目录，否则"这块有没有测过"要靠翻遍 tests/ 才知道。只有表结构、
    没有用例的占位模块不算，建个空目录只是假装覆盖了。"""
    if not _has_behavior(module):
        return

    mirrored = _TEST_MODULES / module.name

    assert mirrored.is_dir(), (
        f"tests/modules/{module.name}/ 缺失，而 app/modules/{module.name}/ 已经有用例代码了。"
    )
