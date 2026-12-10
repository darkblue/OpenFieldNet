# Phase 05 传输实验

```sh
uv sync --locked --all-packages --extra zenoh
.venv/bin/python scripts/benchmark_mavlink.py --zenoh --output /tmp/ofn-transports.json
.venv/bin/python scripts/benchmark_mavlink.py --zenoh --seconds 1 --hz 40 \
  --profiles configs/transport/phase-05-network.json --output /tmp/ofn-impairments.json
```

本地默认样本为同一台 Linux 主机以 200 Hz 注入 3 秒的合成姿态。实际 UDP、TCP、MQTT TLS 和 Zenoh mTLS 使用相同原始字节。MQTT、Zenoh 各有二进制与 JSON 试验，原始样本 28 字节。历史试验使用 `--capture` 读取第四阶段的实际 MAVProxy 原始记录，按文件顺序选取独立可识别的有效帧。实验数据不进入业务分区。读取历史报告和规范化观测不修改源 CRC 或签名字节。

| 正常回环 | 原始样本完成数 | 延迟 P50 / P95 / P99 ms | AoI P95 ms | 端点 CPU |
| --- | ---: | ---: | ---: | ---: |
| UDP | 600 / 600 | 0.057 / 0.147 / 0.374 | 5.1 | 2.24% |
| TCP | 600 / 600 | 0.090 / 0.292 / 3.104 | 5.1 | 4.03% |
| MQTT 二进制 | 600 / 600 | 0.241 / 1.554 / 18.666 | 5.3 | 6.63% |
| MQTT JSON | 600 / 600 | 0.265 / 0.962 / 21.444 | 5.2 | 6.36% |
| Zenoh 二进制 | 600 / 600 | 0.317 / 1.671 / 5.422 | 6.4 | 7.26% |
| Zenoh JSON | 600 / 600 | 0.297 / 1.274 / 3.638 | 5.1 | 5.64% |

组合故障下，每种模式实际收到 523 次，其中 506 个唯一原始样本和 17 次重复；额外的丢失、缓冲与主动过滤分别计数。注入、接收与 AoI 取自同一 Linux 进程的单调时钟。百分位的样本数量以 JSON 为准，包含可见的重复接收。CPU/RSS 只描述测试端点和 Python 调度，排除分别运行的 MQTT broker 和 Zenoh Router。在相同进程内顺序运行各组，RSS 项包括进程常驻缓存。Zenoh 实际传输层帧开销和跨节点单向时间保持未知。MQTT 只计算单向 PUBLISH，排除 TLS/IP/TCP 和 ACK 交互；UDP 模式只计 8 字节的 UDP 头。固定注入和软件中断不代表真实连接或射频行为。

本组没有足够证据更换 MQTT 默认路径。Zenoh 提供独立键空间查询与可用的二进制观测，适合继续做同类收发、边缘快照和动态订阅研究。真实空口、跨独立设备时钟、QoS 事务语义、长期容量另行验证。

[本地原始数据](loopback.json) · [Zenoh 三站证据](zenoh-observation.json) · [历史 SITL 与 QoS 档案](https://github.com/darkblue/OpenFieldNet/actions/runs/48482966379)

### 格式编码实验

另以同一批 5,000 个姿态样本比较原始 MAVLink、紧凑 JSON 和类型化 Protobuf。序列与来源时钟字段保持一致。平均大小为 28.0、364.8 和 102.0 字节。每样本编码 P95 约为 3.88、4.79 和 1.66 µs。MAVLink 的解码包括 CRC 验证和数据投影，结构化解码仅验证已转换的值；计时口径在结果中明确标记。

```sh
uv sync --locked --all-packages --extra format-benchmark
.venv/bin/python scripts/benchmark_formats.py --output /tmp/ofn-formats.json
```

[协议归档 Schema](schema.json) · [历史 SITL](historical.json) · [格式结果](formats.json) · [媒体并发原始数据](media-competition.json)
