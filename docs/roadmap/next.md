# 下阶段计划

已完成纯模拟巡视控制台、按目标授权、请求过期、持久化回执、故障演练及失联安全暂停。
1. 在现有演练数据上实现独立的被动完整性评估。分开显示导航、传感器、通信和时间风险，缺少证据时输出 UNKNOWN。
2. 增加带不确定度的人工站点观察及测试视频时间关联，保留证据来源。
3. 引入具有 CRS、垂直基准和 NoData 的合成 DEM，离线比较路线；受限区与缺失数据必须明确提示。
4. 最后完善历史同步、存储配额、持久化确认和部署加固，在独立 ARM Linux 环境复核性能。

第二阶段已交付独立节点、传输抽象、网络模拟、实验室、站点证据、基础导航诊断、测试视频和合成地形剖面。优先收敛 100 节点的降载与队列上限，复测生产同型数据库，随后扩展持久化实验、导航证据融合和地形/媒体供方。[验收及已知问题](../reviews/phase-02-progress.md)

第三阶段交付了种子化世界、隔离评价、12 个标准实验、可恢复归档、视频帧标注与候选路线证据。下阶段优先做 PostGIS 的容量与浏览器刷新测试，验证 100 节点写入、队列降载和独立时钟测量。随后扩展长实验资源配额、录制媒体目录、地理栅格和物理仿真后端的独立原型。[实施报告](../reviews/phase-03-implementation.md) · [已知问题](../../KNOWN_ISSUES.md)

第四阶段的独立 PX4 SIH 遥测链路包含 GCS 只读网关、协议 Inspector 和实际软件网络对比。后续扩展多 SITL 实例身份、独立站点观测、ULog 解析、统一仿真生命周期和本地时间/空间配准，先验证每项的数据边界，再接可选 Gazebo、3D 与虚拟摄像头。[架构](../architecture/sitl.md) · [第三阶段代码审计](../reviews/phase-03-audit.md)

第五阶段保持 MQTT 默认并交付隔离 Zenoh、协议评估和独立视频。第六阶段优先验证真实 ARM Linux 部署的 mTLS、断电与离线恢复、只读硬件输入，补充 ARM 媒体性能、SRT/HLS、QGroundControl RTSP 与持久化证据，再评估多设备合成容量。[ARM64 就绪度](../deployment/arm64-readiness.md)

5.1 阶段将 ArduCopter 与 PX4 接入独立只读链路，并以三个 ArduCopter 站点验证收件持久化。下一步先验收 Mission Planner Windows 图形客户端并检查双后端长时间并行运行；随后以实际同步事件扩展视频、飞控与站点统一回放，验证 Gazebo 地形、模型和垂直基准，最后评估 ArduRover 及 ARM Linux 上的官方二进制与端侧文件留存。[集成报告](../reviews/phase-51-review.md)

5.2 阶段新增 SITL 动态地面站。后续验证物理独立网络与受限边缘节点的长时缓存，并评估在线证书轮换和跨进程部署。[动态站点架构](../architecture/dynamic-stations.md)

第六阶段新增独立边缘 wheel 和两种 OCI 镜像。第七阶段验证真实 ARM Linux 台架、硬件读取权限与功耗，复测长时离线恢复。[台架计划](../deployment/phase-07-hardware-bench.md)

## Phase 7.2 reference bench

Start with Phase 7.1 ARM64 candidate and Level 0–3 on Raspberry Pi OS Lite 64-bit.
Verify Pi 3B Lite for 24 hours and Pi 4B Standard/Extended for 72 hours.
Capture USB/serial reconnect, static GNSS, UVC and independent media, SSD writes,
systemd/Docker deployment, power, thermal observations, and store recovery.
Windows Mission Planner GUI and signed release provenance have separate acceptance records.

[Bench plan](../deployment/phase-07-hardware-bench.md) · [Release staging](../deployment/phase-07-1-release.md)
