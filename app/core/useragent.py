"""从 User-Agent 里认出浏览器和操作系统。

包一层 `user-agents`（底层是 ua-parser 那份正则库），不自己写匹配：UA 字符串没有规范，主流
浏览器还互相伪装——Edge 的 UA 里同时有 Chrome 和 Safari，手写匹配的顺序错一次就把 Edge 记成
Chrome，而且每出一个新浏览器就要回来改一次。

认不出来留空，绝不猜：库对未知 UA 返回 "Other"，那是它的占位符，不是浏览器名，写进日志会
让人以为真有个叫 Other 的浏览器。

放 core 是因为登录日志和在线设备列表都要它，而模块之间不能互相 import 对方的内部文件。
它不碰 IO，也没有业务概念，纯粹是一段字符串解析。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from user_agents import parse as parse_user_agent

# 库对认不出来的 UA 返回这个字符串
_UNKNOWN = "Other"


class _Family(Protocol):
    """库返回对象里 browser 和 os 共用的形状，这里只取 family。"""

    family: str | None


class _ParsedUserAgent(Protocol):
    """parse() 返回值中本模块用到的那部分。"""

    browser: _Family
    os: _Family


# user-agents 没带 py.typed，导进来的 parse 和它返回的一切都是 Any，属性名拼错也没人报。
# 在这里钉死用到的形状，把 Any 关在这一行之内。
_parse: Callable[[str], _ParsedUserAgent] = parse_user_agent


def parse(user_agent: str | None) -> tuple[str, str]:
    """返回 (浏览器, 操作系统)，认不出的那一项是空串。"""
    if not user_agent:
        return "", ""

    parsed = _parse(user_agent)
    return _clean(parsed.browser.family), _clean(parsed.os.family)


def _clean(family: str | None) -> str:
    if not family or family == _UNKNOWN:
        return ""
    return family
