"""IP → 归属地。三段判断的分界线就是这块唯一会出错的地方。"""

from __future__ import annotations

import pytest

from app.infra.ipregion import (
    LOCAL_ADDRESS,
    UNKNOWN_ADDRESS,
    UNKNOWN_IP,
    IpRegion,
    get_ip_region,
    set_ip_region,
)


class FixedLookup:
    def __init__(self, region: str | None = "中国|广东省|深圳市") -> None:
        self.region = region
        self.asked: list[str] = []

    def search(self, ip: str) -> str | None:
        self.asked.append(ip)
        return self.region


class ExplodingLookup:
    def search(self, ip: str) -> str | None:
        raise RuntimeError("地址库坏了")


@pytest.mark.parametrize(
    "ip",
    [None, "", "testclient", "localhost", "10.0.0.1.5", "not an ip", "1.2.3.4, 5.6.7.8"],
)
def test_anything_that_is_not_an_ip_reads_as_unknown(ip: str | None) -> None:
    """反代配错时这一列会是主机名、"unknown"，甚至一整串 X-Forwarded-For。"""
    assert IpRegion().locate(ip) == UNKNOWN_IP


@pytest.mark.parametrize(
    "ip", ["127.0.0.1", "10.0.0.9", "192.168.1.1", "172.16.0.1", "::1", "fd00::1"]
)
def test_inner_addresses_are_not_looked_up(ip: str) -> None:
    """内网地址查也查不出东西，v4 v6 都算。"""
    lookup = FixedLookup()

    assert IpRegion(lookup).locate(ip) == LOCAL_ADDRESS
    assert lookup.asked == []


def test_a_public_address_goes_to_the_lookup() -> None:
    lookup = FixedLookup()

    assert IpRegion(lookup).locate("1.1.1.1") == "中国|广东省|深圳市"
    assert lookup.asked == ["1.1.1.1"]


def test_without_a_lookup_a_public_address_is_unknown() -> None:
    """没接地址库是默认状态：IP 照常记，地名留"未知"。"""
    assert IpRegion().locate("1.1.1.1") == UNKNOWN_ADDRESS


def test_a_lookup_that_finds_nothing_is_unknown() -> None:
    assert IpRegion(FixedLookup(region=None)).locate("1.1.1.1") == UNKNOWN_ADDRESS


def test_a_broken_lookup_does_not_take_the_caller_down() -> None:
    """归属地只是日志上的一列展示信息，为它让登录或者整批日志写失败不成比例。"""
    assert IpRegion(ExplodingLookup()).locate("1.1.1.1") == UNKNOWN_ADDRESS


def test_surrounding_spaces_are_tolerated() -> None:
    assert IpRegion().locate(" 10.0.0.9 ") == LOCAL_ADDRESS


def test_the_singleton_can_be_replaced() -> None:
    """接了真的地址库之后在 lifespan 里装上，测试里换掉。"""
    set_ip_region(IpRegion(FixedLookup(region="火星")))

    assert get_ip_region().locate("1.1.1.1") == "火星"

    set_ip_region(None)
    assert get_ip_region().locate("1.1.1.1") == UNKNOWN_ADDRESS
