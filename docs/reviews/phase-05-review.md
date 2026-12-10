# 第五阶段交付与验收

第五阶段从第四阶段有效提交继续，保留 MQTT 5 和现有核心系统。加装协议能力声明、隔离 Zenoh、UDP/TCP 回环参考传输与历史标记。历史回放仍走独立读取路径；业务实时消费拒绝显式回放帧。Provider 接口分开视频来源查询和 WebRTC 信令。仓库 AGENTS.md 已追加传输、测试、数据一致性、安全与资源规则。

## 实测结果

- **通信。** Zenoh 1.10.2 mTLS 路由器、三个独立证书站点、原始签名帧、规范 JSON、快照查询及禁止读取身份发布均验证通过。Zenoh 容器和原生 ARM64 GitHub 执行器都运行了实际收发。既有 MQTT 保留相同生产语义。二进制和结构化样本在 QoS 0/1/2 正常回环各收到 100/100 条。协议确认与业务持久化确认为独立事件。[传输验证](https://github.com/darkblue/OpenFieldNet/actions/runs/48483392114)
- **同一真实历史输入。** 通过 CI 读取第四阶段实际录制的 MAVProxy 原始流，UDP、TCP、MQTT TLS 和 Zenoh mTLS 正常窗口各收到 40/40 条唯一有效帧。组合故障下各收到 24/40。回环真实接收使用同一个单调钟，网络条件由软件注入。历史记录与实时设备状态独立。[历史负载记录](../benchmarks/phase-05/historical.json)
- **合成负载协议比较。** 本机六种协议／格式组合正常组各收到 600 条唯一消息，故障组每种收到 506 条唯一消息和 17 次重复。正常组 MQTT 二进制 P95 为 1.554 ms，Zenoh 二进制为 1.671 ms。P99 分别为 18.666、5.422 ms。短时单机试验受调度和连接启动影响，样本不用于做普遍性的协议排序。[方法及原始结果](../benchmarks/phase-05/README.md)
- **编码格式。** 5,000 个等义 ATTITUDE 样本验证规范化来源、时间和值在三种格式中的一致性。平均原始 MAVLink 28.0 字节、JSON 364.8 字节、类型化 Protobuf 102.0 字节。编解码包含所述格式的验证或投影开销，Protobuf 条目仅验证实验类型，不迁移运行时 schema。[编解码数据](../benchmarks/phase-05/formats.json)
- **真实视频。** MediaMTX 1.22.1 收到 FFmpeg 合成 H.264，Chromium 通过 WebRTC 解码 640×360。一次 3.000 秒的接收窗口有 45 帧、约 468.1 kbps，观测到零 RTP 丢包和零接收器丢帧。端到端视频延迟没有经过验证的采集时钟，记录为未知。内部 RTSP 由认证 FFprobe 确认，匿名访问得到 401。关闭媒体服务后约 2.61 秒在浏览器观测到中断，中心健康且 MQTT 设备序号继续增加。[媒体 CI](https://github.com/darkblue/OpenFieldNet/actions/runs/48483154388) · [媒体原始数据](../benchmarks/phase-05/media-competition.json)
- **媒体竞争。** 仅遥测及单路视频并发各采样 8 次，两组的中心状态请求 P95 分别为 12.09、7.49 ms，观测龄 P95 为 1,008、989 ms。这组短窗数据表明持续收到遥测，无法区分负载差异和采样时机。单次 Docker 采样中，MediaMTX 在有流时使用 21.49 MiB 内存、0.56% CPU；同时中心使用 125 MiB、2.48%，MQTT broker 使用 2.58 MiB、0.19%。资源与 NetIO 快照包含累计量，具体窗口码率由实际 RTP 字节计算。[并发实验原始数据](../benchmarks/phase-05/media-competition.json)

## 结论与剩余工作

MQTT 继续作为默认协议，因为既有设备身份、ACL、运维和状态语义已经验证。这一规模的性能测量无法证明应更换默认实现。Zenoh 可用于隔离实验中的按键查找和边缘快照，仍需真实跨主机与长时容量验证。MAVLink 适合作为原始证据归档，JSON 便于人工排查，Protobuf 可在字段和兼容性确定后评估结构化带宽。

三个站点各自留下接收证据，不会将站点记录当作新设备事件。现有测试覆盖重复、乱序、迟到和回放隔离。跨站长期持久化、站点离线历史补传及持久化确认尚未在 Zenoh 中集成。N01–N08 的单项软件故障矩阵已有执行档案；N09–N10 的既有容器恢复证据来自核心 MQTT 系统。另在本机实际停止并重启 Zenoh mTLS 路由器，客户端报告断开、拒绝断连期间的发送，重新连接后只接收新遥测。跨主机恢复与长时拥塞仍待独立验证。[Zenoh 恢复数据](../benchmarks/phase-05/zenoh-recovery.json) · [矩阵及证据](https://github.com/darkblue/OpenFieldNet/actions/runs/48483392114)

第三方 GCS 保留第四阶段的 QGroundControl/MAVProxy 只读 MAVLink 兼容证据。QGroundControl 5.1.5 的 RTSP 视频在 Linux 隔离媒体网络中实际解码，客户端报告 640×360。[QGroundControl 数据](../benchmarks/phase-05/qgc-rtsp.json) Mission Planner、HLS 和虚拟摄像头待验证。可选加密 SRT 输入已和默认 RTSP 输入分别完成 H.264 RTSP 与实际浏览器播放验收。[SRT 与 RTSP CI](https://github.com/darkblue/OpenFieldNet/actions/runs/48484972524) · [SRT 浏览器证据](../benchmarks/phase-05/media-srt.json)

Protocol Lab 展示已执行的报告，改变实验参数或发起新的运行走 CLI。100 节点扩容、完整网络拓扑发现和生产历史恢复有独立后续任务。

本机磁盘几乎耗尽，保留既有用户卷及旧预览。镜像构建和实际浏览器媒体验收使用托管 CI，默认媒体仅映射回环 ICE。原生 ARM64 的两种遥测 SDK 已可执行，媒体 ARM64 只核对了镜像架构。下一阶段优先进行 ARM Linux 实机的只读接收、功耗、SQLite 断电恢复和密钥轮换试验。[ARM64 说明](../deployment/arm64-readiness.md) · [媒体部署](../architecture/media.md)

最终代码的默认运行时验收包含 53 项 Python 测试与 9 项 Playwright 测试，另有 PostgreSQL、旧 MQTT 恢复及 ARM64 镜像验证。媒体、协议和第四阶段 SITL 各有独立真实运行流程。此阶段本机另执行了 Zenoh 无客户端证书连接反向测试，握手被拒绝。

[核心回归](https://github.com/darkblue/OpenFieldNet/actions/runs/48484277373) · [媒体回归](https://github.com/darkblue/OpenFieldNet/actions/runs/48484277327) · [协议回归](https://github.com/darkblue/OpenFieldNet/actions/runs/48484277303) · [SITL 回归](https://github.com/darkblue/OpenFieldNet/actions/runs/48484277225)

第五阶段保留 60 条真实 PX4 模拟报文供离线协议对照。CI 直接读取固定样本并复用同一输入。[样本与校验值](../../fixtures/mavlink/README.md)
