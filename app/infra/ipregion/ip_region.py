"""三段判断（非法 IP / 内网 / 公网）、地址库端口、全局单例。

这个模块不认识任何一种地址库格式：公网地址交给 `RegionLookup`，接哪个库、库文件在哪，
是 lifespan 那一步的事。整块的来龙去脉见包根的 `__init__.py`。
"""

from __future__ import annotations

import ipaddress
from typing import Protocol

import structlog

logger = structlog.get_logger(__name__)

# 和 RuoYi 的取值保持一致，前端和存量报表都按这几个字符串认。
UNKNOWN_IP = "XX XX"
LOCAL_ADDRESS = "内网IP"
UNKNOWN_ADDRESS = "未知"


class RegionLookup(Protocol):
    """公网 IP 的归属地查询。查不到返回 None，不要抛。"""

    def search(self, ip: str) -> str | None: ...


class IpRegion:
    """把一个 IP 串变成能写进日志的一句地名。"""

    def __init__(self, lookup: RegionLookup | None = None) -> None:
        self._lookup = lookup

    def locate(self, ip: str | None) -> str:
        """永远返回一个可以直接落库的字符串，绝不抛异常。

        归属地是日志上的一列展示信息，为它让一次登录或者一批日志写失败，代价和收益完全
        不成比例。
        """
        address = _parse(ip)
        if address is None:
            return UNKNOWN_IP
        # is_private 已经涵盖了回环、链路本地和各段私有地址，v4 v6 都算。
        if address.is_private:
            return LOCAL_ADDRESS
        if self._lookup is None:
            return UNKNOWN_ADDRESS

        try:
            return self._lookup.search(str(address)) or UNKNOWN_ADDRESS
        except Exception:
            logger.exception("IP 归属地查询失败")
            return UNKNOWN_ADDRESS


def _parse(ip: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not ip:
        return None
    try:
        return ipaddress.ip_address(ip.strip())
    except ValueError:
        # 反向代理配错时这一列会是 "unknown"、主机名，甚至一整串 X-Forwarded-For
        return None


# --- 全局单例 ---------------------------------------------------------------
# 后台的日志消费协程和登录用例都要用，两边都拿不到请求上下文。默认不带地址库，
# 接了库之后在 lifespan 里 set_ip_region(IpRegion(MyLookup()))。

_ip_region: IpRegion | None = None


def get_ip_region() -> IpRegion:
    global _ip_region
    if _ip_region is None:
        _ip_region = IpRegion()
    return _ip_region


def set_ip_region(ip_region: IpRegion | None) -> None:
    """装上真正的地址库，或者在测试里换掉。传 None 表示重置。"""
    global _ip_region
    _ip_region = ip_region
