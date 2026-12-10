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
