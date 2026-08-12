"""ip2region 地址库适配器。库文件由 `xdb_file.py` 现合成，不依赖那份 10MB 的真库。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from app.infra.ipregion import UNKNOWN_ADDRESS, IpRegion
from app.infra.ipregion.xdb import BUNDLED_V4_XDB, Ip2RegionLookup
from tests.infra.ipregion.xdb_file import write_v4_xdb

# 现在的库是 `国家|省份|城市|运营商|国家码`
SHENZHEN = ("1.2.0.0", "1.2.255.255", "中国|广东省|深圳市|电信|CN")
BEIJING = ("2.3.0.0", "2.3.255.255", "中国|北京市|北京市|联通|CN")
NOWHERE = ("3.4.0.0", "3.4.255.255", "0|0|0|0|0")
# 2.x 那批老库是 `国家|区域|省份|城市|运营商`，末段是运营商而不是国家码
OLD_LIBRARY = ("4.5.0.0", "4.5.255.255", "中国|0|广东省|广州市|电信")


@pytest.fixture
def xdb_path(tmp_path: Path) -> str:
    segments = [SHENZHEN, BEIJING, NOWHERE, OLD_LIBRARY]
    return str(write_v4_xdb(tmp_path / "ip2region_v4.xdb", segments))


@pytest.fixture
def lookup(xdb_path: str) -> Iterator[Ip2RegionLookup]:
    lookup = Ip2RegionLookup(v4_path=xdb_path)
    yield lookup
    lookup.close()


@pytest.mark.parametrize("ip", ["1.2.0.0", "1.2.3.4", "1.2.255.255"])
def test_a_public_address_reads_as_one_line(lookup: Ip2RegionLookup, ip: str) -> None:
    """两个端点也要查得到：段索引里的 IP 是倒着存的，写错的话二分只在中间落得下。"""
    assert lookup.search(ip) == "中国 广东省 深圳市 电信"


def test_a_repeated_field_is_not_said_twice(lookup: Ip2RegionLookup) -> None:
    """直辖市的省和市是同一个词。"""
    assert lookup.search("2.3.4.5") == "中国 北京市 联通"


def test_an_old_library_still_reads_right(lookup: Ip2RegionLookup) -> None:
    """2.x 的老库末段是运营商，别当成国家码丢掉。"""
    assert lookup.search("4.5.6.7") == "中国 广东省 广州市 电信"


def test_an_all_empty_record_is_nothing(lookup: Ip2RegionLookup) -> None:
    """库里的空字段是字符串 "0"，五段全空时不该拼出一串 0。"""
    assert lookup.search("3.4.5.6") is None


def test_an_address_outside_every_segment_is_nothing(lookup: Ip2RegionLookup) -> None:
    assert lookup.search("9.9.9.9") is None


def test_without_the_v6_library_an_ipv6_address_is_nothing(lookup: Ip2RegionLookup) -> None:
    """v6 库是另一份 35MB 的文件，不配也得能用。"""
    assert lookup.search("2001:db8::1") is None


def test_the_wrong_library_in_a_slot_fails_at_assembly(xdb_path: str) -> None:
    """配反了只会让归属地静悄悄变成"未知"，所以在装配时就拦。"""
    with pytest.raises(ValueError, match="IPv6"):
        Ip2RegionLookup(v6_path=xdb_path)


def test_a_missing_file_fails_at_assembly(tmp_path: Path) -> None:
    with pytest.raises(OSError):
        Ip2RegionLookup(v4_path=str(tmp_path / "不存在.xdb"))


def test_a_file_that_is_not_a_library_fails_at_assembly(tmp_path: Path) -> None:
    path = tmp_path / "假的.xdb"
    path.write_bytes("这不是地址库".encode() * 100)

    with pytest.raises(ValueError):
        Ip2RegionLookup(v4_path=str(path))


def test_the_bundled_library_is_there_and_answers() -> None:
    """仓库自带那份是默认配置用的，漏进 .gitignore 或者没打进 wheel 都得在这里被发现。

    地名跟着库走：更新了 `data/` 里那个文件，这一行大概率要跟着改，那是提醒不是故障。
    """
    lookup = Ip2RegionLookup(v4_path=str(BUNDLED_V4_XDB))

    assert lookup.search("114.114.114.114") == "中国 江苏省 南京市"
    assert lookup.search("8.8.8.8") == "United States California Google LLC"

    lookup.close()


def test_what_the_library_cannot_place_is_unknown(lookup: Ip2RegionLookup) -> None:
    """查不到和没接库在对外表现上是同一件事。"""
    ip_region = IpRegion(lookup)

    assert ip_region.locate("1.2.3.4") == "中国 广东省 深圳市 电信"
    assert ip_region.locate("9.9.9.9") == UNKNOWN_ADDRESS
