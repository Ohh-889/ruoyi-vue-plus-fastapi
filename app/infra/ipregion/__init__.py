"""IP → 归属地。对应 RuoYi 的 `AddressUtils.getRealAddressByIP()`。

    ip_region.py   三段判断、`RegionLookup` 端口、全局单例
    xdb.py         ip2region 的 xdb 地址库
    data/          自带的那份库文件，怎么更新见它旁边的 README

分三步，和 RuoYi 一样：解析不出 IP 就是 `XX XX`，内网地址不查（查也查不出东西），
只有公网地址才轮到地址库。

**库文件跟着仓库走**，和 RuoYi 把 `ip2region_v4.xdb` 打进 jar 一个取舍：拉下来就有归属地，
不用先做一次部署配置。代价是仓库里多 11MB 且删不掉，所以更新库的默认做法不是换这个文件，
而是配 `IP_REGION_V4_XDB_PATH` 指到新的那份。IPv6 的库 35MB，没进仓库。

换成别家的库（MaxMind 的 mmdb、内部的 IP 台账）是再写一个 `RegionLookup`，在 lifespan 里
`set_ip_region()` 装上，`xdb.py` 一行不用动。

放 infra 是因为实现要 mmap 一个几十 MB 的文件；`core/` 不能碰这种东西，也正因为如此，
归属地是在**落库那一步**才解析的（`modules/operlog/sink.py`、`modules/logininfor`），
不在采集端 —— core 不能 import infra。
"""

from app.infra.ipregion.ip_region import (
    LOCAL_ADDRESS,
    UNKNOWN_ADDRESS,
    UNKNOWN_IP,
    IpRegion,
    RegionLookup,
    get_ip_region,
    set_ip_region,
)

__all__ = [
    "LOCAL_ADDRESS",
    "UNKNOWN_ADDRESS",
    "UNKNOWN_IP",
    "IpRegion",
    "RegionLookup",
    "get_ip_region",
    "set_ip_region",
]
