# Phase 04 PX4 SIH 与 GCS 验证

## 实际验证

在 Ubuntu 24.04 AMD64 GitHub 托管执行器上，从固定提交构建并启动 PX4 1.16.0 SIH。PX4 在本地脚本中报告 250 Hz 模型循环，并持续输出 MAVLink UDP。该次直接启动还记录了 PX4 ULog。[PX4 实际启动证据](https://github.com/darkblue/OpenFieldNet/actions/runs/48475491066)

运行第二组测试时，在只启用回环接口的 Linux 网络命名空间内启动 PX4、mTLS Mosquitto、中心归档和 MAVProxy 1.8.75。比较中心 HTTP 归档的十六进制内容与 MAVProxy 原始日志，找到 95 条完全相同的原始帧，包含 8 种消息。关停后中心将当前遥测标为陈旧；重启 PX4 后确认新会话收到报文。网关证书对原始数据、采集状态、模拟操作发布三个目标均收到 MQTT 5 拒绝码 135。历史读取未把 SITL 记录写入 Operations 的实时设备状态。[CI 证据](https://github.com/darkblue/OpenFieldNet/actions/runs/48477783217) · [验收记录](../results/phase-04-sitl-mavproxy.json)

| 客户端 | 版本 | 兼容性 |
| --- | --- | --- |
| MAVProxy | 1.8.75，Linux 无头 | 实际收到心跳、姿态、GPS、局部位置和供电状态。比较的完整报文与中心档案字节一致。 |
| QGroundControl | 5.1.5，Linux x86_64 | 实际通过网关识别 PX4 System 1 / Component 1。中心同时收到心跳、姿态和 WGS84 位置；两侧同时确认用时 5.406 秒。 |
| Mission Planner | Windows | 预留隔离 UDP 观察方式，当前没有实测结果。 |

QGroundControl 的发现由实际客户端日志验证。MAVProxy 的字节一致性另由原始日志验证。执行器测得 PX4 构建输出 385 MiB、QGroundControl AppImage 187 MiB，早一轮同版本的三次短运行 ULog 为 370,605 至 602,977 字节。[QGroundControl CI](https://github.com/darkblue/OpenFieldNet/actions/runs/48477008502) · [验收记录](../results/phase-04-sitl-qgc.json)

GCS 可接收只读消息。客户端通常会回发心跳并请求参数或任务信息。网关不接收 UDP 回包，依赖双向会话的功能可能呈现等待超时或不完整状态。仅在隔离仿真网络中运行。没有设置用于发布的公网 UDP/TCP 端口。

## 完整容器与浏览器

通过 `make sitl` 在空白 AMD64 GitHub 执行器上构建前端、核心镜像及独立 PX4 SIH 镜像。通过私有 Web 入口验证中心实时及历史 API，检查 broker、采集器和地面站网关均无宿主机端口映射。Chromium 在实时 Inspector 收到 HEARTBEAT 和姿态，在 REPLAY 查看真实归档帧的十六进制字节并切换到下一帧。一次资源采样中，采集与 PX4 容器使用 90.38 MiB 内存、10.33% CPU，地面站网关使用 88.44 MiB 内存、3.30% CPU。该执行器的 Docker 构建缓存总量为 4.042 GB。容器样本为启动后约 40 秒的瞬时读数。[Compose 与浏览器运行](https://github.com/darkblue/OpenFieldNet/actions/runs/48477783217)

## 测试范围

- 实际 PX4 与 MQTT 测试覆盖启动、连续接入、离线陈旧、重启后新会话、原始日志和权限。合成单元测试覆盖 v1/v2、签名字节保留、坐标单位、CRC、重复、迟到、越权类型和回放隔离。
- 默认核心 CI 验证 52 项 Python 测试、8 项浏览器端到端测试、Compose、PostgreSQL、Broker 恢复、原生 ARM64。ARM64 结果针对核心运行时。[核心 CI](https://github.com/darkblue/OpenFieldNet/actions/runs/48477783345)
- SITL 的多地面站、仿真坐标与地形/视频联动、故障真实标签评估以及长时日志配额尚未完成。
- 协议性能来自同机软件仿真，不包含通信链路的真实射频影响。[性能报告](phase-04-protocol-performance.md)

## 标准验收场景

| 编号 | 输入与预期 | 实际结果 |
| --- | --- | --- |
| SITL-01 | 固定 PX4 提交启动 SIH，模型循环和启动脚本正常 | AMD64 CI 通过，250 Hz 模型循环 |
| SITL-02 | 真实 PX4 通过 TLS broker 给中心及第三方地面站连续发帧 | AMD64 CI 通过，MAVProxy 95 条原始帧逐字节一致；QGroundControl 识别 System 1 / Component 1 |
| SITL-03 | WGS84 定点整型、毫米与弧度正确转换，接收时间和源时钟分开 | 合成转换测试通过；真实试验中心收到姿态与 GLOBAL_POSITION_INT |
| SITL-04 | 启动后接到心跳，断开时报告状态 | 真实 PX4 试验验证启动、健康和陈旧 |
| SITL-05 | 外部杀死 PX4 进程，监督器报告失败 | 已实现进程退出检查，非正常退出场景待执行 |
| SITL-06 | 停止并再次启动同一个仿真，中心识别新会话 | AMD64 CI 通过，新会话再次与 MAVProxy 同时收到遥测 |
| SITL-07 | 同会话重复帧、启动时钟倒序帧进入独立历史，实时值不回退 | 合成夹具通过；真实 MQTT 重排对账未执行 |
| SITL-08 | 关停 PX4 后，原接收值显示陈旧 | AMD64 CI 通过 |
| SITL-09 | 两个固定站和一个移动站保留各自对同一 SITL 设备的观测来源 | SITL 多站接入待实现；默认 Mock 站点仍通过核心 CI |
| SITL-10 | 录制有效原始帧并经认证历史接口访问，历史查询与实时投影隔离 | PX4 ULog 和 MAVProxy 记录实际生成；中心归档、游标和真实报文浏览器回放隔离测试通过 |
| SITL-11 | 控制消息、非授权发布及额外 UDP/TCP 入口拒绝 | 合成控制帧与错误身份被网关拒绝；真实 TLS 拒绝 GCS 写入，Compose 验证三项服务无宿主机端口映射 |
| SITL-12 | 将虚拟摄像头时钟和姿态证据关联 | 待完成摄像头与 SITL 关联 |
| SITL-13 | 将模拟飞行位置和合成地形基准关联 | 待完成场景坐标配准 |
| SITL-14 | SITL 资源不足时继续运行核心仿真 | 默认核心 CI 与可选 SITL 独立部署；受控资源耗尽实验待执行 |
