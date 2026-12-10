# 第五阶段审计

以第五阶段分支的验收提交为起点。回顾 AGENTS.md、路线图、更新及限制、前五阶段的研发与测试记录，并检查当前模块和部署。第五阶段遗留的 QGroundControl RTSP 实测和固定 PX4 离线样本已在前置提交归档。

| 范围 | 状态 | 依据 |
| --- | --- | --- |
| PX4 SIH、MAVLink 和单向 GCS | 已验证 | 实际 PX4、完整帧、中心与 MAVProxy 逐字节对照、QGroundControl 的 MAVLink 发现。 |
| MQTT 和 Zenoh | 已验证 | MQTT 保持默认。Zenoh 在独立网络以 mTLS 运行，有三站收件、查询和断连恢复实测。 |
| 视频 | 已验证 | 实际 WebRTC 播放及故障隔离，RTSP 与加密 SRT 输入，QGroundControl 5.1.5 的 RTSP H.264 解码。 |
| SITL 观测 | 部分实现 | 现有业务站点是 Mock。独立 Zenoh 收件实验与 SITL 中心原始归档分开。 |
| 飞控日志 | 部分实现 | PX4 能生成 ULog，MAVLink 字节可录制回放；缺少统一 ULog/DataFlash/TLog 字段查询。 |
| 空间和时钟 | 部分实现 | MAVLink 保留 WGS84、NED、原始时钟单位；暂无多日志时钟映射或场景基准配准。 |
| ArduPilot / Mission Planner | 未实现 | 缺少实际运行测试和部署入口；Windows 客户端需独立验证。 |

开发机仍为 AMD64（2 核配额、8 GiB 内存），开始时磁盘完全耗尽。删除可重建前端依赖和已知临时实验缓存后约 80 MiB 可用，保留原有容器、卷、日志及实验。大镜像、图形化客户端与双 SITL 验收在 GitHub Actions 运行。

[阶段 05 验收](phase-05-review.md) · [SITL 证据](phase-04-sitl.md)

## Phase 06 启动复核

基线 `8b8506f` 为 Phase 5.2 合并后的 main。复核路线图、变更、限制、架构及各阶段报告。工作区实际运行 58 项 Python 测试，通过。桌面所在 Linux AMD64 工作区磁盘曾达 100%，移除部分可重建缓存后约 21 MiB 可用。容器构建及硬件架构验收使用既有 GitHub Actions，前序报告与本轮新测数据分别记录。

| 前置能力 | 复核结果与证据 |
| --- | --- |
| 默认 MQTT 5 与可选 Zenoh | 5.2 的实际 TLS、QoS、Zenoh 可达性和隔离访问证据齐全。 |
| PX4、ArduCopter 与原始 MAVLink | 5.1 双后端实际运行，已有只读 GCS 与原始字节完整性证据。 |
| QGroundControl 与 Mission Planner | QGC 发现及 RTSP 观看已实测。Mission Planner Windows 客户端仍需人工复测。 |
| ULog / DataFlash / TLog 与坐标 | 原生日志解析与显式坐标配准通过 5.1。真实垂直基准与自动时间对齐仍需测量。 |
| 注册、退出、边缘 WAL 与回传 | 5.2 实测独立站点、断开回传时本地收件、提交确认、消息去重与重启。共享文件隔离和历史不回灌实时投影已建立。 |
| 独立媒体 | MediaMTX、WebRTC、RTSP/SRT 软件验收有历史证据。硬件编码及 ARM 边缘媒体负载尚无实测。 |
| ARM64 | 已有原生核心镜像和 Zenoh 收发。独立边缘软件包、实机性能及硬件驱动需要单独验证。 |

优先抽出现有 WAL、会话与关闭机制，保持站点库表、MQTT 主题和接收确认兼容。新增无中心依赖的机器人服务、本地采集及诊断，并用原生 AMD64/ARM64 runner 验收。Windows GCS 限制继续保留，避免把软件验收外推至物理平台。

[双 SITL](phase-51-review.md) · [动态站点与传输](phase-52-review.md) · [ARM64 基线](../deployment/arm64-readiness.md)
