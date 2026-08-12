"""合成一份最小的 ip2region xdb，免得测试要下载 10MB 的真库。

v4 库（结构版本 3）的布局，整数一律小端：

    头部 256B      结构版本 u16 | 索引策略 u16 | 生成时间 u32 | 段索引起 u32 | 段索引止 u32
                   | IP 版本 u16 | 运行期指针字节数 u16
    向量索引 512KB  按 IP 的前两个字节分成 256×256 格，每格 8B：该格第一条和最后一条段索引的
                   文件偏移。查询先落格再在这一小段里二分。
    段索引 14B/条   起始 IP 4B | 结束 IP 4B | 数据长度 u16 | 数据偏移 u32
    数据区          region 字符串，UTF-8，没有分隔符，靠上面的偏移和长度取

**v4 的两个 IP 在段索引里是倒着存的**（客户端的 `_v4_sub_compare` 从后往前比，为了兼容早年
的小端编码）。正着写的话二分永远落不到区间里，查什么都是空串。
"""

from __future__ import annotations

import ipaddress
import struct
from collections.abc import Sequence
from pathlib import Path

_HEADER_LENGTH = 256
_VECTOR_INDEX_LENGTH = 256 * 256 * 8
_INDEX_ENTRY_LENGTH = 14
_STRUCTURE_V3 = 3
_IPV4_ID = 4

# 一条段：起始 IP、结束 IP、region 字符串
type Segment = tuple[str, str, str]


def write_v4_xdb(path: Path, segments: Sequence[Segment]) -> Path:
    """写一份只含这些段的 v4 库。

    段要按 IP 升序给，而且一段不能跨 /16 —— 真的生成器会把跨段的指针抄进每一格向量索引，
    这里不做那件事，跨了的段查不出来。
    """
    data = bytearray()
    placed: list[tuple[bytes, bytes, int, int]] = []
    for start, end, region in segments:
        start_ip = ipaddress.IPv4Address(start).packed
        end_ip = ipaddress.IPv4Address(end).packed
        if start_ip[:2] != end_ip[:2]:
            raise ValueError(f"{start}-{end} 跨了 /16")
        encoded = region.encode()
        placed.append(
            (start_ip, end_ip, _HEADER_LENGTH + _VECTOR_INDEX_LENGTH + len(data), len(encoded))
        )
        data += encoded

    index_start = _HEADER_LENGTH + _VECTOR_INDEX_LENGTH + len(data)
    vector = bytearray(_VECTOR_INDEX_LENGTH)
    index = bytearray()
    for order, (start_ip, end_ip, data_ptr, data_length) in enumerate(placed):
        index += start_ip[::-1] + end_ip[::-1] + struct.pack("<HI", data_length, data_ptr)

        entry_ptr = index_start + order * _INDEX_ENTRY_LENGTH
        slot = (start_ip[0] * 256 + start_ip[1]) * 8
        if vector[slot : slot + 8] == bytes(8):
            vector[slot : slot + 4] = struct.pack("<I", entry_ptr)
        vector[slot + 4 : slot + 8] = struct.pack("<I", entry_ptr)

    header = bytearray(_HEADER_LENGTH)
    header[0:20] = struct.pack(
        "<HHIIIHH",
        _STRUCTURE_V3,
        1,  # 索引策略，客户端不读
        0,  # 生成时间
        index_start,
        index_start + (len(placed) - 1) * _INDEX_ENTRY_LENGTH,
        _IPV4_ID,
        4,  # 运行期指针字节数，决定库最大能有多少字节
    )

    path.write_bytes(bytes(header) + bytes(vector) + bytes(data) + bytes(index))
    return path
