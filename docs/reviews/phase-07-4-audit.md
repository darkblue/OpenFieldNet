# Phase 7.4 架构审计

对照基线为 Phase 7.3 的 `a322df2`（PR #14）。开始开发时 GitHub 的 `main` 已进入 `e4f8c0a`（PR #15），包含 Xbox 1708 诊断及归档。工作从该版本继续。

| 核查项 | 已有行为和本阶段处理 |
| --- | --- |
| 操作协议与授权 | `operations.py` 协议含 request_id、device_id、epoch、expires_at、Request/Receipt，中心在 API 按 actor 和设备授权。模拟接收还检查会话、租约和 TTL。保留线上协议。 |
| 中心账本 | `op_tables.py` 中 request_id 主键；`Operations.submit` 先在事务中登记和审计，再单次发布。相同请求查询原结果，相同 ID 不同内容冲突。发送与数据库登记间断可留下 unconfirmed。 |
| 局部原子性与重启 | `patrol.Ledger` 以 SQLite WAL 和 BEGIN IMMEDIATE 将虚拟状态、唯一回执写在同一事务。重启后回执可查询和重报；重启触发的仿真安全暂停另行审计。 |
| 确认边界 | 应用回执经中心持久化后才 settle。MQTT PUBACK/PUBCOMP 是协议确认。重连不会从中心账本补发旧操作。 |
| 已有测试 | `test_operations.py` 覆盖并发保留、重试与冲突、拒绝真机 ID、过期/会话校验、租约和回放隔离。Phase 7.4 对普通计数器单独验证数据库故障、进程异常和多路径重复。 |
| 传输与排队 | MQTT 是默认业务链路。Zenoh mTLS 在实验适配器中；二者不同确认语义。现有替代性合成数据采用限长队列；历史确认流程、媒体服务和在线控制各自独立。SQLite 单写者争用仍需测量，逻辑网络延迟与文件写入耗时不可混算。 |
| 原始事件与观测 | MAVLink 的 TelemetryEvent 与 ReceptionRecord 已区分原报文、来源和独立站点会话。多个站收同一原报文只增加收件证据。站点本地 WAL、中心版本隔离及回执沿用已有实现。 |
| 共享故障 | Dynamic Topology 分开显示站点观测与回传状态。两条逻辑连接仍可经过同一 broker、网卡或进程，多个逻辑接收者不能证明物理路径冗余。 |
| 通信与回放 | Simulator 已有种子化 NetworkSimulation 和 CommunicationQuality，Protocol Lab 已汇总 MQTT/Zenoh、历史和媒体证据。Unified Replay 按显式时钟锚点关联数据，已有站点、风险、日志、控制器和录像轨道。新实验仅经读取报告接入。 |

## 基线验证

切换到 e4f8c0a 后，变更前执行完整 pytest，103 项通过。GitHub 主分支上 PR #15 的云端与 ArduCopter 流程均已成功。PR #14 的 PX4 SIH 和原生 Edge 流程均已成功。
