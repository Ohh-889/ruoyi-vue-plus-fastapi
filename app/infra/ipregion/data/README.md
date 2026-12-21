# 自带的 IP 归属地库

`ip2region_v4.xdb` —— 公网 IPv4 的归属地数据，`../xdb.py` 读它。放进仓库是为了拉下来就能用，
和 RuoYi 把它打进 jar 是同一个取舍。

| 项 | 值 |
| --- | --- |
| 来源 | https://github.com/lionsoul2014/ip2region `data/ip2region_v4.xdb` |
| 版本 | commit `dab9c6ec5d748f0ba62ea5d18cff92a6e51b6f20`（2026-08-10） |
| sha256 | `95e00400137b517ef97ad0f3c808ff8ca397575d8669bec1b7f32948ff13a7f6` |
| 大小 | 11MB |
| 许可 | [上游许可全文](LICENSE.md)（Apache-2.0 OR MIT） |

## 更新它

**默认做法是不动这个文件**：下载新库放到部署机上，配 `IP_REGION_V4_XDB_PATH` 指过去。
xdb 是压缩过的二进制，git 存不了增量，在这里换一次文件就是仓库永久多 11MB，而且历史里删不掉。

真要连自带的这份一起换（比如数据实在太旧，新部署开箱就该拿到准的），钉住 commit 再下，
别拉 `master`——那样每次构建拿到的库都不一样，"上周还认得出这个 IP"没法复现：

```bash
sha=<commit>
curl -L -o app/infra/ipregion/data/ip2region_v4.xdb \
  "https://raw.githubusercontent.com/lionsoul2014/ip2region/$sha/data/ip2region_v4.xdb"
shasum -a 256 app/infra/ipregion/data/ip2region_v4.xdb
```

换完把上表三行一起改掉，跑一遍 `uv run pytest tests/infra/ipregion`——那里有一条用真库查
`114.114.114.114` 的用例，库换了它会失败，那是提醒不是故障。

## IPv6

`ip2region_v6.xdb` 有 35MB，没进仓库。要认 IPv6 就自己下载并配 `IP_REGION_V6_XDB_PATH`，
不配的话 IPv6 来源的地址是"未知"，内网和非法 IP 照样判得出来。
