"""新增租户时那个套餐下拉框里的一项。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TenantPackageOption:
    """只有编号和名称。

    RuoYi 的 `selectList` 回的是完整 VO，这里砍到两个字段：下拉框用不上 `menu_ids`，而那一列
    最长 3000 字符，一个部署有几十个套餐就是几十份白传的菜单 id。
    """

    id: int
    package_name: str | None
