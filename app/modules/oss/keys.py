"""对象 key 怎么拼。

形状沿用 RuoYi 的 `OssClient.getPath`：`前缀/年/月/日/uuid.后缀`。按日期分目录不是为了好看
—— 对象存储的列举接口按 key 前缀走，全平铺在桶根下时，运维想看"昨天传了什么"只能列举整个桶。

多出来的是租户段。RuoYi 没有它，只靠 uuid 不可猜；加上之后，"清掉某租户的全部文件"变成一次
前缀删除，租户退租时不用回表捞 key 一个个删。

key 一旦写进 `sys_oss.file_name` 就不能再变：下载和删除都拿它去桶里找。改这里只影响以后
新传的文件，历史文件按当时的规则存着，照样能用。
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime

from app.core.tenant import get_current_tenant_id

# 最后一个点之后的那一段，长成什么样才算扩展名：ASCII 字母数字，不超过 16 个。
#
# 用户传上来的名字里可能有 `报告.2026.最终版`，把最后一段一律当扩展名会拼出 `.最终版`
# 这种 key。这条规则让那类名字退化成"没有后缀"，代价是真叫 `.压缩包` 的文件也没有后缀 ——
# key 里带不带后缀只影响对象存储控制台里好不好认，业务侧读的是 `original_name`。
_SUFFIX_PATTERN = re.compile(r"^[A-Za-z0-9]{1,16}$")


def file_suffix(original_name: str) -> str:
    """从原文件名里取后缀，**带点**（`.png`）。取不到就是空串。"""
    _, dot, suffix = original_name.rpartition(".")
    if not dot or not _SUFFIX_PATTERN.match(suffix):
        return ""
    return f".{suffix}"


def build_object_key(*, prefix: str, suffix: str) -> str:
    """拼一个不会撞的对象 key。

    uuid 用 hex 形式，不带连字符：有些对象存储的控制台按 `-` 断词展示，带上之后一个文件名
    会被折成好几段。
    """
    tenant_id = get_current_tenant_id()
    segments = [
        part
        for part in (prefix.strip("/"), tenant_id, datetime.now(UTC).strftime("%Y/%m/%d"))
        if part
    ]
    segments.append(f"{uuid.uuid4().hex}{suffix}")
    return "/".join(segments)
