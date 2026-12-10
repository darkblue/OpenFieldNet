# Phase 04 PX4 SIH 与 GCS 验证

## 实际验证

在 Ubuntu 24.04 AMD64 GitHub 托管执行器上，从固定提交构建并启动 PX4 1.16.0 SIH。PX4 在本地脚本中报告 250 Hz 模型循环，并持续输出 MAVLink UDP。该次直接启动还记录了 PX4 ULog。[PX4 实际启动证据](https://github.com/darkblue/OpenFieldNet/actions/runs/48475491066)

运行第二组测试时，在只启用回环接口的 Linux 网络命名空间内启动 PX4、mTLS Mosquitto、中心归档和 MAVProxy 1.8.75。比较中心 HTTP 归档的十六进制内容与 MAVProxy 原始日志，找到 79 条完全相同的原始帧，包含 8 种消息。关停后中心将当前遥测标为陈旧；重启 PX4 后确认新会话收到报文。网关证书对原始数据、采集状态、模拟操作发布三个目标均收到 MQTT 5 拒绝码 135。历史读取未把 SITL 记录写入 Operations 的实时设备状态。[CI 证据](https://github.com/darkblue/OpenFieldNet/actions/runs/48476643796) · [验收记录](../results/phase-04-sitl-mavproxy.json)

| 客户端 | 版本 | 兼容性 |
| --- | --- | --- |
| MAVProxy | 1.8.75，Linux 无头 | 实际收到心跳、姿态、GPS、局部位置和供电状态。比较的完整报文与中心档案字节一致。 |
| QGroundControl | 5.1.5，Linux x86_64 | 实际通过网关识别 PX4 System 1 / Component 1。中心同时收到心跳、姿态和 WGS84 位置；两侧同时确认用时 2.932 秒。 |
| Mission Planner | Windows | 预留隔离 UDP 观察方式，当前没有实测结果。 |

QGroundControl 的发现由实际客户端日志验证。MAVProxy 的字节一致性另由原始日志验证。执行器测得 PX4 构建输出 385 MiB、QGroundControl AppImage 187 MiB，三次短运行的 ULog 为 370,605 至 602,977 字节。[QGroundControl CI](https://github.com/darkblue/OpenFieldNet/actions/runs/48477008502) · [验收记录](../results/phase-04-sitl-qgc.json)

GCS 可接收只读消息。客户端通常会回发心跳并请求参数或任务信息。网关不接收 UDP 回包，依赖双向会话的功能可能呈现等待超时或不完整状态。仅在隔离仿真网络中运行。没有设置用于发布的公网 UDP/TCP 端口。

## 测试范围

- 实际 PX4 与 MQTT 测试覆盖启动、连续接入、离线陈旧、重启后新会话、原始日志和权限。合成单元测试覆盖 v1/v2、签名字节保留、坐标单位、CRC、重复、迟到、越权类型和回放隔离。
- 默认核心 CI 验证 52 项 Python 测试、8 项浏览器端到端测试、Compose、PostgreSQL、Broker 恢复、原生 ARM64。ARM64 结果针对核心运行时。[核心 CI](https://github.com/darkblue/OpenFieldNet/actions/runs/48476643933)
- SITL 的多地面站、仿真坐标与地形/视频联动、故障真实标签评估以及长时日志配额尚未完成。
- 协议性能来自同机软件仿真，不包含通信链路的真实射频影响。[性能报告](phase-04-protocol-performance.md)
