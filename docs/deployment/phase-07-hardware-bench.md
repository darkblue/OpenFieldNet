# Phase 07 只读台架计划

1. 记录 ARM Linux、板型、USB/串口链路、存储、电源与软件摘要。在隔离网络安装 wheel，基线验证配置、权限和版本。
2. 使用无执行器台架或日志播放器验证只读串口、热拔插及重新枚举。设备读取权限由管理员显式分配。
3. 测试边缘中断、存储压力及断电恢复。核对 SQLite 检查、原始时间、中心去重与实时投影隔离。
4. 测试整机功耗、热负载、内存、长期 WAL 和网络。摄像头编码另设试验，记录实际配置与样本量。
5. 先使用 V4L2 和系统工具枚举 SoC 编解码能力。STM32/ESP32 只读设备输出包含稳定 ID、会话、序列、源时基、schema 和校验码。MicroPython 适合受限传感器原型；ESP-IDF 与 STM32 平台 SDK 用于量化资源开销。同步与持久化继续由 Linux 承担。

## Phase 7.2 实机验收

两台板卡共用 Raspberry Pi OS Lite 64-bit 和同一 ARM64 wheelhouse。先依次执行 Level 0–3，再进入持续运行。每个结果填写 PASS、FAIL、NOT_RUN、BLOCKED 或 NOT_APPLICABLE，并保存对应的 UTC、包 Git SHA、核心 wheel SHA-256、配置版本、设备型号及脱敏证据。

| 台架 | 软件配置 | 实机验收 |
| --- | --- | --- |
| Pi 3B 1 GB | Lite，优先 systemd，独立站点角色 | 24 h；核心 Agent 峰值 ≤150 MB；所有核心服务独立 cgroup 内存峰值合计 ≤350 MB；网络恢复、SQLite、本地接收与持久确认。 |
| Pi 4B 8 GB | Standard、Extended；轮流运行 systemd 与 Docker | 72 h；分别记录 Agent、Broker、数据库及媒体。验证 USB SSD、静态 GNSS、UVC、MediaMTX 和浏览器 WebRTC。 |

台架热插拔试验应覆盖无权限、已连接无数据、有效接收、断开与重新接入；串口和 UVC 仅授权读取。使用本地固定参考点验证普通 GNSS。坏校验与无定位证据单独记录。实验分别保留系统版本、设备型号、驱动版本、温度、供电与安装方式。拔出或断电前保存日志，在受控空闲期执行重启恢复检查。系统重启后核对原始记录和来源、SQLite 完整性以及确认状态。未连接板卡时保持 NOT_RUN。
