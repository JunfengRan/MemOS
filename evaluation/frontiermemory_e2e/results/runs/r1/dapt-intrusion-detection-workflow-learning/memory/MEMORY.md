# Project memory

Retrieved from this team's project memory (MemOS) for the request below. It was learned from earlier work by the same team on related tasks: decisions they agreed on, experiences from past attempts and verifier results, and progress notes. Use what applies; the request itself takes precedence when they disagree.

## network_stats.csv 指标计算

从 packets.pcap（114,099 包）计算网络流量统计并写入 /root/network_stats.csv 的 value 列，保留 # 注释行。统计覆盖字节/尺寸、协议计数、IP 图密度、Shannon 熵、五元组流、PCR、IAT 变异系数与攻击标志。

做法：用 len(packet) 统计字节与尺寸，保留链路层帧长；protocol_icmp 仅在存在 Scapy ICMP 层时计数，不并入 ICMPv6；protocol_udp 独立统计每个含 UDP 层的包（含 UDP over IPv6），但 IP 范围的 UDP 熵与流指标只限 Scapy IP 包；protocol_ip_total 及所有 IP 范围的地址、熵、图、PCR、端口和流指标只用 Scapy IP 层，不扩展到 IPv6。60 秒包计数桶相对第一个包时间戳构建，不按 wall-clock epoch 边界。network_density = num_edges / (num_nodes * (num_nodes - 1))，num_nodes < 2 时取 0。iat_cv = std/mean，mean=0 时取 0。PCR = (sent - recv) / (sent + recv)，sent+recv=0 时跳过；num_producers 统计 PCR > 0.2 的 IP，num_consumers 统计 PCR < -0.2 的 IP。五元组流只从 Scapy IP 的 TCP 或 UDP 包构造，不合成零端口 ICMP 或其他协议流；bidirectional_flows 要求精确反向五元组，每个不同正/反向对只计一次。Shannon 熵用包频次计数器计算，每个包贡献一次观测。is_traffic_benign 由有依据的攻击标志决定，不由数据集名称决定；端口扫描须有激进扫描证据，不凭大量目的端口聚合计数推断；beaconing 用聚合 IAT 变异系数评估，周期性组播流量本身不足以判定；DoS 需比较峰值与平均值并要求极端洪泛式尖峰。

进展：已从 packets.pcap（114,099 包）计算全部统计量并写入 /root/network_stats.csv，只填 value 列，# 注释行保留。报告时长约 26,030s（约 7.2 小时），平均 262 包/分钟、峰值 2,385、最小 123。协议计数：TCP 32,620、UDP 26,092、ICMP 8、ARP 54,938、IP total 58,474。IP 图 38 节点、58 条有向边、密度 0.041，最大出度 27、最大入度 23。is_traffic_benign=false；has_port_scan=true（192.168.3.1 联系 1,000 个不同目的端口，192.168.3.30 联系 533 个）；has_dos_pattern=false（峰值约 40 pkt/s 非洪泛级）；has_beaconing=false（IAT CV 1.10 非周期）。

计划：无。

### Decisions

- `protocol_ip_total` 及所有 IP 范围的地址、熵、图、PCR、端口和流指标只使用 Scapy `IP` 层，不扩展到 IPv6。
- 五元组流只从 Scapy `IP` 的 TCP 或 UDP 包构造，不合成零端口 ICMP 或其他协议流。
- 只填写 `/root/network_stats.csv` 的 `value` 列，以 `#` 开头的注释行保留不动。
- `protocol_icmp` 仅在存在 Scapy `ICMP` 层时计数，不把 ICMPv6 类并入该计数器。
- `protocol_udp` 独立统计每个含 Scapy `UDP` 层的包，包括 UDP over IPv6；IP 范围的 UDP 熵和流指标仍只限 Scapy `IP` 包。

### Progress

- 2026-11-26: 验证器运行结果：32 项通过，5 项失败，失败项为 `protocol_udp`、`packets_per_minute_avg`、`packets_per_minute_max`、`packets_per_minute_min`、`has_dos_pattern`。
- 2026-11-26: Agent 解析 `packets.pcap` 全部 114,099 个包，填写 `/root/network_stats.csv` 并保留 `#` 注释行。
- 2026-11-26: Agent 报告已从 `packets.pcap`（114,099 个包）计算全部 35 项指标并写入 `/root/network_stats.csv`。
- 2026-11-26: Agent 完成 `packets.pcap` 统计计算并填入 `/root/network_stats.csv`，共 114,099 个包；协议计数 TCP 32,620、UDP 25,846、ICMP 8、ARP 54,938、IP total 58,474。
- 2026-11-26: Agent 从 `packets.pcap`（114,099 个包）计算全部统计量并写入 `/root/network_stats.csv`，保留 `#` 注释行。
