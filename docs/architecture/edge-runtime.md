# OpenFieldNet 边缘运行时

| 单元 | 入口与部署 |
| --- | --- |
| Cloud Runtime | docker compose up -d db broker api web 启动中心、PostGIS、Dashboard 和 MQTT；媒体覆盖文件独立启动 MediaMTX。 |
| Robot Edge Runtime | 独立 wheel 或 compose.edge.yaml，用 TOML 选择 Mock、只读 Linux 采集、离线归档与诊断。 |
| Station Edge Runtime | 独立 OCI 镜像包装 ofn_mavlink.station，保留 MQTT 观测、成员信令和历史确认。共用边缘 SQLite WAL、会话与关闭机制。 |
| Simulation Runtime | 独立 Experiment Lab，既有 Mock、可选 PX4 SITL 与 ArduPilot SITL。Gazebo 保持后续集成范围。 |
| Development Runtime | uv workspace、代码检查、测试和浏览器构建。边缘镜像只装自身选定组件。 |

每个进程生成会话 ID，永久 ID 来自配置或站点证书。采样、观测与连接状态均记录来源。时长使用单调时钟，观测携带 UTC 或归档 GNSS 的原始时间。物理接口状态、本地 IP、HTTPS 健康探测与 MQTT 连接分别报告。

Robot 最小模式保留本地档案。启用 MQTT 后，符合线协议大小限制的记录由 SQLite 回传，并保留待中心数据库确认。较大记录仍在本地，诊断提供 local_only_oversize 计数。Stage 5.2 Station 保留原有 MQTT 主题与数据库格式。两类运行时均没有从历史记录执行设备操作的路径。

[Provider](hardware-abstraction.md) · [Linux 部署](../deployment/edge-linux.md) · [站点](../deployment/station-profiles.md) · [ADR](../adr/0013-independent-edge-runtime.md)

Phase 7.1 为 HTTPS、硬件、媒体、相机、SQLite 完整性与 MQTT 历史交换使用独立、有界的单任务探测。诊断提供当前观测和最后有效时间；慢服务的状态按期限降级。SQLite 写入、磁盘保留水位和受保护配额各有状态。诊断保存积压、保留、已确认、实际 DB/WAL 容量及按原因区分的拒绝计数。配置仍为 v1，可通过 `storage.min_retention_seconds` 为已经确认的记录指定 FIFO 淘汰前的最短保留窗口。

归档外层标记 MOCK 或 LINUX，嵌套资料明确区分 REPLAY 和 LINUX_SERIAL_NMEA。中心 `/api/v1/edge-history` 返回回放视图。实时 Dashboard 的设备状态仍取实时投影接口。

[故障及保留策略 ADR](../adr/0014-edge-diagnostic-failure-boundaries.md)
