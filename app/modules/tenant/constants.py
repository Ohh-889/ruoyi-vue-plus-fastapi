"""模块内不需要配置化的常量。"""

from __future__ import annotations

from enum import StrEnum

# 用户数量不限。RuoYi 用 -1 表示，不是 NULL，判断上限时要先挡掉这个值。
UNLIMITED_ACCOUNTS = -1

# menu_ids 列里的分隔符。
MENU_ID_SEPARATOR = ","


class TenantStatus(StrEnum):
    """租户和租户套餐共用的状态。取值沿用 RuoYi。"""

    NORMAL = "0"
    DISABLED = "1"
