# Project memory

Retrieved from this team's project memory (MemOS) for the request below. It was learned from earlier work by the same team on related tasks: decisions they agreed on, experiences from past attempts and verifier results, and progress notes. Use what applies; the request itself takes precedence when they disagree.

## network_stats.csv 统计填充

从 packets.pcap（114,099 个包）计算网络流量统计量并填入 /root/network_stats.csv 的 value 列，保留 # 注释行。统计覆盖字节与包长、IAT 变异系数、PCR 生产者/消费者、每分钟包数、网络密度、协议计数、IP 范围熵与图指标、五元组流及攻击标志。

做法：用 RawPcapReader 取原始记录，再手动按 Ether 解析负载；字节与包长统计用 len(packet) 覆盖每个捕获包，保留链路层帧长。IP 范围指标（地址、熵、图、PCR、端口、流）只用 Scapy IP 层，不扩展到 IPv6；protocol_icmp 仅在存在 Scapy ICMP 层时计数，不合并 ICMPv6；protocol_udp 独立统计每个含 Scapy UDP 层的包（含 UDP over IPv6）。Shannon 熵用包频次计数器计算，每个包贡献一次观测。iat_cv 取 std/mean，mean=0 时取 0。PCR 取 (sent - recv) / (sent + recv)，sent+recv=0 时跳过；num_producers 为 PCR > 0.2 的 IP 数，num_consumers 为 PCR < -0.2 的 IP 数。packets_per_minute_avg/max/min 以首包时间戳为基准构建非空 60s 桶，统计每桶包数后跨桶取平均/最大/最小。network_density 取 num_edges / (num_nodes * (num_nodes - 1))，num_nodes < 2 时取 0。五元组流仅由 Scapy IP 的 TCP 或 UDP 包构造；bidirectional_flows 要求精确反向五元组，每个正/反向对只计一次。

进展：已从 packets.pcap（114,099 个包）计算全部统计量并写入 /root/network_stats.csv，只填 value 列，# 注释行保留不动。熵与端口结果：源 IP 熵 2.48 bits、目的 IP 熵 2.46 bits、源端口熵 4.34 bits、目的端口熵 4.28 bits；唯一源端口 1,713、唯一目的端口 1,675。流统计：3,569 条唯一流（3,353 TCP、214 UDP），其中 1,759 条双向。图指标：38 个节点、58 条有向边、密度 0.041，最大出度 27、最大入度 23。分析标志：is_traffic_benign 为 false，has_port_scan 为 true，has_dos_pattern 为 false，has_beaconing 为 false。判定依据：端口扫描须有能证明激进扫描的证据，不凭数据集名称或大量目的端口的聚合计数推断；DoS 需比较峰值与平均值并要求极端洪泛式尖峰；beaconing 用聚合 IAT 变异系数评估，周期性组播流量本身不足以判定；is_traffic_benign 由有依据的攻击标志决定，而非数据集名称。

计划：无。

### Decisions

- `packets_per_minute_avg/max/min` 按时间戳以 60s 分桶统计每桶包数，再跨桶取平均/最大/最小。
- `protocol_ip_total` 及所有 IP 范围的地址、熵、图、PCR、端口和流指标只使用 Scapy `IP` 层，不扩展到 IPv6。
  - Earlier (superseded): IP 范围的 UDP 熵和流指标仍只限 Scapy `IP` 包。
- 五元组流仅由 Scapy `IP` 的 TCP 或 UDP 包构造，不合成零端口 ICMP 或其他协议流。
- 只填写 `/root/network_stats.csv` 的 `value` 列，以 `#` 开头的注释行保留不动。
- PCR 取 `(sent - recv) / (sent + recv)`，sent+recv=0 时跳过；`num_producers` 为 PCR > 0.2 的 IP 数，`num_consumers` 为 PCR < -0.2 的 IP 数。

### Experiences

- 计算 pcap 统计量并填写 network_stats.csv｜IP 范围指标被扩展到 IPv6，ICMPv6 被并入 protocol_icmp｜IP 范围指标只用 Scapy IP 层；protocol_icmp 只在 Scapy ICMP 层存在时计数
- 解析 packets.pcap 并计算网络统计量｜Scapy 默认读取对链路层类型告警，首包结构异常｜用 RawPcapReader 取原始记录，再手动按 Ether 解析负载

### Progress

- 2026-11-26: 验证器报告 6 项失败：`protocol_udp`、`packets_per_minute_avg`、`packets_per_minute_max`、`packets_per_minute_min`、`src_ip_entropy`、`dst_ip_entropy`；其余 31 项通过。
- 2026-11-26: 已分析 packets.pcap（114,099 个数据包）并填写 /root/network_stats.csv 全部指标。
- 2026-11-26: Agent 报告已从 `packets.pcap`（114,099 个包）计算全部 35 项指标并写入 `/root/network_stats.csv`。
- 2026-11-26: Agent 完成 `packets.pcap` 统计计算并填入 `/root/network_stats.csv`，共 114,099 个包。
- 2026-11-26: 已从 `packets.pcap`（114,099 个包）计算全部统计量并写入 `/root/network_stats.csv`。
