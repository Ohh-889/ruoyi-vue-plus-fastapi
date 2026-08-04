"""这封验证码邮件长什么样：主题、纯文本正文、HTML 正文。

HTML 放在 templates/ 下的独立文件里，不拼在 Python 字符串里：改文案和配色的人不必读代码，
模板也能直接拖进浏览器看效果。

纯文本版不是可选项。只有 HTML 的信在纯文本客户端里是一片空白，反垃圾评分也会扣，所以
`build_message` 把它做成了必填参数。两份内容要一起改。

模板引擎建在这个模块里，因为目前只有它发 HTML 邮件。第二个模块也要发时把下面这个
Environment 提到公共位置，模板文件仍然各自留在自己的模块里——文案是业务的一部分。
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

SUBJECT = "登录验证码"

_TEMPLATE = "verify_code.html"

# autoescape 打开：现在填进模板的只有自己生成的数字码，但下一个变量很可能是用户填的昵称，
# 那时候漏了转义就是一封谁都能往里塞 HTML 的信。
_templates = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=select_autoescape(["html"]),
)


def render_text(code: str, ttl: timedelta) -> str:
    return (
        f"您本次的登录验证码是 {code}，{_minutes(ttl)} 分钟内有效。"
        "如果不是您本人操作，请忽略这封邮件。"
    )


def render_html(code: str, ttl: timedelta) -> str:
    return _templates.get_template(_TEMPLATE).render(code=code, expire_minutes=_minutes(ttl))


def _minutes(ttl: timedelta) -> int:
    """有效期换算成信里那句"几分钟内有效"。

    向下取整，不足一分钟也说 1 分钟：说成 0 分钟等于告诉用户这个码是废的。
    """
    return max(1, int(ttl.total_seconds() // 60))
