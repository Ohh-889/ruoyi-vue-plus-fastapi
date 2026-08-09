"""IP → 归属地。对应 RuoYi 的 `AddressUtils.getRealAddressByIP()`。

分三步，和 RuoYi 一样：解析不出 IP 就是 `XX XX`，内网地址不查（查也查不出东西），
只有公网地址才轮到地址库。

**地址库本身不在这里，也不在这个仓库里。** RuoYi 把 11MB 的 `ip2region_v4.xdb` 打进 jar，
那份数据会过期、会让仓库变重，而且多数自建部署的流量全是内网地址，根本用不上。这里留一个
`RegionLookup` 端口：不接就是"未知"，要接就实现一个 `search()`（ip2region 的 xdb、
MaxMind 的 mmdb、内部的 IP 台账都行），在 lifespan 里 `set_ip_region()` 装上。

放 infra 是因为真正的实现会持有一个几十 MB 的内存映射；`core/` 不能碰这种东西，也正因为
如此，归属地是在**落库那一步**才解析的（`modules/operlog/sink.py`、`modules/logininfor`），
不在采集端 —— core 不能 import infra。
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
