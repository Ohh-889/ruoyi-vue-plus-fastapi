"""守门测试：两条约束错了都**不会立刻报错**，所以卡在这里。

和别的测试不同，这两条不验行为，验的是"源码里不许出现某种写法"。看起来很土，但它们盯的
两个失败模式一个是偶发丢消息、一个是越权读别人的收件箱 —— 都不会在开发环境暴露。
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

MODULE_ROOT = Path(__file__).resolve().parents[3] / "app" / "modules" / "notification"
API_ROOT = MODULE_ROOT / "api"

# 只有这个文件能写游标上的 next_seq
SEQUENCE_OWNER = "sequence.py"


def _python_files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*.py") if "__pycache__" not in p.parts]


def test_only_sequence_module_writes_next_seq() -> None:
    """★ next_seq 的写入点必须唯一。

    绕过 sequence.py 直接 UPDATE 会破坏"取号序 = 提交序 = 可见序"这条不变式，
    而症状是偶发丢消息、没有任何错误日志、排查成本以月计。见 sequence.py 顶部的论证。

    只查"写"不查"读"：读它是合法的（sync 要算落后多少）。判据是这一行里同时出现 next_seq
    和赋值/递增的痕迹。
    """
    offenders: list[str] = []
    write_pattern = re.compile(r"next_seq\s*(=[^=]|\+=)|next_seq=|next_seq\s*\+\s*1")

    for path in _python_files(MODULE_ROOT):
        if path.name == SEQUENCE_OWNER:
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            # 注释和文档里提到它是可以的 —— 事实上到处都在解释它
            if stripped.startswith("#") or stripped.startswith('"'):
                continue
            if "next_seq" in line and write_pattern.search(line):
                offenders.append(f"{path.name}:{lineno}: {stripped}")

    assert not offenders, (
        "只有 sequence.py 能写 sys_notify_cursor.next_seq，下面这些地方绕过了它：\n"
        + "\n".join(offenders)
    )


def _endpoint_functions(path: Path) -> list[ast.AsyncFunctionDef]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef)
        and any(
            isinstance(d, ast.Call)
            and isinstance(d.func, ast.Attribute)
            and isinstance(d.func.value, ast.Name)
            and d.func.value.id == "router"
            for d in node.decorator_list
        )
    ]


@pytest.mark.parametrize("path", _python_files(API_ROOT), ids=lambda p: p.name)
def test_no_endpoint_accepts_a_user_id(path: Path) -> None:
    """★ 接口签名里不许出现 user_id。

    收件箱四张表（inbox / cursor / bcast_state / preference）不带 tenant_id，所以失去了
    scoping.py 的自动租户过滤这道保险。换来的纪律是：user_id 永远取自 CurrentUserDep，
    绝不接受客户端传入 —— 这是唯一的越权防线。

    要看别人的收件箱没有这个功能；要统计就按 msg_id 聚合（走 ix_sys_notify_inbox_msg）。
    """
    offenders = [
        f"{path.name}:{fn.lineno}: {fn.name}(... {arg.arg} ...)"
        for fn in _endpoint_functions(path)
        for arg in (*fn.args.args, *fn.args.kwonlyargs)
        if arg.arg == "user_id"
    ]

    assert not offenders, "接口不许收 user_id，它必须来自 CurrentUserDep：\n" + "\n".join(offenders)


def test_the_guard_actually_sees_endpoints() -> None:
    """上面那条在找不到端点时会空转通过，先确认它真的在看东西。"""
    found = sum(len(_endpoint_functions(p)) for p in _python_files(API_ROOT))
    assert found >= 15, f"只找到 {found} 个端点，守门测试可能没生效"
