# Project memory

Retrieved from this team's project memory (MemOS) for the request below. It was learned from earlier work by the same team on related tasks: decisions they agreed on, experiences from past attempts and verifier results, and progress notes. Use what applies; the request itself takes precedence when they disagree.

## network_stats.csv 统计填充

填充 /root/network_stats.csv 的 value 列，按 Scapy 层解析 pcap 计算字节/包长、五元组流、60 秒包计数桶、IAT 变异系数、网络密度、PCR 与协议计数等指标，保留注释行不动。

做法：用 RawPcapReader 读原始记录后手动按 Ether 解析载荷；字节与包长统计用 len(packet) 覆盖每个捕获包，保留链路层帧长。bidirectional_flows 要求精确反向五元组，每个正/反向对只计一次。60 秒包计数桶以首个包时间戳为基准构建非空桶，不用墙钟 epoch 边界。iat_cv 取 std/mean，mean=0 时取 0。network_density 取 num_edges/(num_nodes*(num_nodes-1))，num_nodes<2 时取 0。PCR 按 (sent-recv)/(sent+recv)，sent+recv=0 时跳过；num_producers 计 PCR>0.2 的 IP，num_consumers 计 PCR<-0.2 的 IP。protocol_icmp 只在 Scapy ICMP 层存在时计数，不合并 ICMPv6。protocol_ip_total 及所有 IP 范围的地址、熵、图、PCR、端口和流指标只用 Scapy IP 层，不扩展到 IPv6。五元组仅从 IP 的 TCP 或 UDP 包构造。protocol_udp 独立统计每个含 UDP 层的包（含 UDP over IPv6）。Shannon 熵用包频次计数器计算。只填写 value 列，# 注释行保留。

进展：Agent 报告源 IP 熵 2.48 bits、目的 IP 熵 2.46 bits、源端口熵 4.34 bits、目的端口熵 4.28 bits，唯一源端口 1,713、唯一目的端口 1,675；时长约 26,030s，平均 262 包/分钟、峰值 2,385、最低 123；协议分布 TCP 32,620、UDP 26,092、ICMP 8、ARP 54,938、IP total 58,474；IAT 均值 0.228s、方差 0.063、CV 1.10，23 个生产者、13 个消费者。Agent 将 is_traffic_benign 填为 false、has_port_scan 填为 true（192.168.3.1 接触 1,000 个不同目的端口，192.168.3.30 接触 533 个）、has_dos_pattern 填为 false、has_beaconing 填为 false。

判定经验：is_traffic_benign 应由有依据的攻击标志推导，不由数据集名称决定；不得仅凭数据集名称或大量目的端口的聚合计数推断端口扫描，须有激进扫描证据；不得将短时速率突发判为 DoS，需比较峰值与平均值并要求极端洪泛式尖峰；用聚合 IAT 变异系数评估 beaconing，周期性组播流量本身不足以判定。

计划：无事实中明确写出的后续安排。

### Decisions

- `protocol_ip_total` 及所有 IP 范围的地址、熵、图、PCR、端口和流指标只使用 Scapy `IP` 层，不扩展到 IPv6。
- 五元组仅从 Scapy `IP` 的 TCP 或 UDP 包构造，不合成零端口 ICMP 或其他协议流。
- 只填写 `/root/network_stats.csv` 的 `value` 列，以 `#` 开头的注释行保留不动。
- `protocol_icmp` 只在 Scapy `ICMP` 层存在时计数，不合并 ICMPv6 类。
- `protocol_udp` 独立统计每个含 Scapy `UDP` 层的包，包括 UDP over IPv6；IP 范围的 UDP 熵与流指标仍只限 Scapy `IP` 包。

### Experiences

- 解析 packets.pcap 计算网络统计量｜Scapy 对 pcap 链路层类型告警，直接解析不可靠｜用 RawPcapReader 读原始记录后手动按 Ether 解析载荷

### Progress

- 2026-11-26: Agent 报告已分析 packets.pcap（114,099 个数据包）并填写 /root/network_stats.csv 的全部指标。
- 2026-11-26: Agent 用 scapy 解析 `packets.pcap` 全部 114,099 个包，填写 `/root/network_stats.csv` 的 `value` 列并保留 `#` 注释行。
- 2026-11-26: Agent 报告已从 `packets.pcap`（114,099 个包）计算全部 35 项指标并写入 `/root/network_stats.csv`。
- 2026-11-26: Agent 完成 `packets.pcap` 统计计算并填入 `/root/network_stats.csv`，共 114,099 个包。
- 2026-11-26: Agent 从 `packets.pcap`（114,099 个包）计算全部统计量并写入 `/root/network_stats.csv`。
