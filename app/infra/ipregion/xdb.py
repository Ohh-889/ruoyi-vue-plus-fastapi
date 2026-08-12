"""ip2region 的 xdb 地址库。

包一层官方的 `py-ip2region`，不自己解析 xdb：那是一个带头部、向量索引和二分段索引的私有
二进制格式，客户端和数据文件的结构版本必须配套，版本不匹配读出来是乱码而不是报错。

v4 和 v6 是两个独立的文件，各配各的。仓库里自带了 v4 那份（`data/`，见它旁边的 README），
不配任何东西就能用；v6 的库 35MB，没进仓库，配了才装，不配的话 IPv6 来源的地址是"未知"。

装配在 `app/lifecycle.py`。
"""

from __future__ import annotations

import mmap
import re
from pathlib import Path
from typing import Protocol

from ip2region import searcher as xdb_searcher
from ip2region import util as xdb_util

# 仓库自带的 v4 库。跟着包走，装成 wheel 也在里面。
BUNDLED_V4_XDB = Path(__file__).parent / "data" / "ip2region_v4.xdb"

# 库里的空字段是这个字符串，不是空串
_EMPTY_FIELD = "0"
# 末段的 ISO 国家码：CN、US。两个大写字母的运营商名不存在，不会误伤
_COUNTRY_CODE = re.compile(r"^[A-Z]{2}$")


class _Searcher(Protocol):
    """xdb 查询器里本模块用到的那部分。传 bytes 形式的 IP，查不到返回空串。"""

    def search(self, ip: bytes) -> str: ...


class _Version(Protocol):
    """`xdb_util.IPv4` / `xdb_util.IPv6` 这两个常量的形状。`byte_num` 是 4 或 16。"""

    id: int
    name: str
    byte_num: int


# py-ip2region 没带 py.typed，从它导进来的一切都是 Any，属性名拼错也没人报。
# 用到的形状就上面两个，在这里钉死。
_IPV4: _Version = xdb_util.IPv4
_IPV6: _Version = xdb_util.IPv6


class Ip2RegionLookup:
    """按 IP 版本挑一份 xdb 来查，实现 `RegionLookup`。

    装得起来就一定查得动：路径不对、文件不是 xdb、v6 的库配到了 v4 那一格，全部在构造时
    抛，不留到第一条日志落库时才发现 —— 那时归属地只会静悄悄地变成"未知"。
    """

    def __init__(self, v4_path: str | None = None, v6_path: str | None = None) -> None:
        self._searchers: dict[int, _Searcher] = {}
        self._maps: list[mmap.mmap] = []
        try:
            if v4_path:
                self._load(v4_path, _IPV4)
            if v6_path:
                self._load(v6_path, _IPV6)
        except Exception:
            # v4 已经映射上了 v6 才炸的话，进程会带着一份没人引用的映射退出
            self.close()
            raise

    def search(self, ip: str) -> str | None:
        packed: bytes = xdb_util.parse_ip(ip)
        searcher = self._searchers.get(len(packed))
        if searcher is None:
            # 只配了 v4 的库，来的是 IPv6
            return None
        return _to_location(searcher.search(packed))

    def close(self) -> None:
        """撤掉映射。装它的 lifespan 退出时调。"""
        self._searchers.clear()
        for mapped in self._maps:
            mapped.close()
        self._maps.clear()

    def _load(self, path: str, version: _Version) -> None:
        # 结构版本比这个客户端认识的还新时在这里抛。官方建议只在启动时验一次，每次查询都验
        # 会拖慢响应。
        xdb_util.verify_from_file(path)
        actual: _Version | None = xdb_util.version_from_header(xdb_util.load_header_from_file(path))
        if actual is None or actual.id != version.id:
            found = actual.name if actual else "认不出版本"
            raise ValueError(f"{path} 是 {found} 的地址库，这一项要的是 {version.name} 的")

        # mmap 而不是整份读进内存：v6 那份 35MB，读进来就是 35MB 常驻，映射进来只有真正查到
        # 的页会占内存，多个进程还共用同一份。ip2region 的 buffer 模式对这个缓冲区只做下标和
        # 切片，mmap 两样都支持，而且没有文件句柄的读写位置，天然能并发查。
        #
        # 换库要写成新文件再 mv 覆盖：原地改这个文件，进程读到的是改了一半的映射。
        with open(path, "rb") as handle:
            mapped = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        self._maps.append(mapped)
        self._searchers[version.byte_num] = xdb_searcher.new_with_buffer(version, mapped)


def _to_location(region: str) -> str | None:
    """把库里的一条记录拼成一句能直接落库的地名。

    现在的 v4 / v6 库是 `国家|省份|城市|运营商|国家码`，2.x 那批老库是
    `国家|区域|省份|城市|运营商`，段数一样但含义不同，所以不按位置取，只做三件事：

    - 末段是国家码就丢掉（`中国|江苏省|南京市|0|CN`），它和第一段的国家名重复，
      老库没有这一段，判两个大写字母就能分开
    - 空字段整段丢掉，别拼出"中国 0 0 南京市"。RuoYi 是拿整串 replace("0", "未知")，
      那会把运营商名字里的 0 一起改掉
    - 相邻的重复段丢掉，直辖市的省和市是同一个词

    用空格拼是跟 `XX XX`、`内网IP` 保持一个形态：竖线是库的内部格式，不该漏到审计页上。
    """
    fields = region.split("|")
    if fields and _COUNTRY_CODE.match(fields[-1].strip()):
        fields = fields[:-1]

    parts: list[str] = []
    for field in fields:
        field = field.strip()
        if not field or field == _EMPTY_FIELD or (parts and parts[-1] == field):
            continue
        parts.append(field)
    return " ".join(parts) or None
