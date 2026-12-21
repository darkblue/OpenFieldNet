# Phase 8.5 基线

主线 89f7ca77ad2e42fbb0e6b69f0abbb84fdda233361b72e439e86fcd60987c8139，PR #27 至 #32 已合并；VERSION 0.8.4，阶段 8.4。公开预览 v0.8.4-preview.1 指向该提交，原生构建 gha-50561403257.1 通过。开始时工作区干净。云端 AMD64 基线 361 个 Python 用例通过，66.45 秒。

| 范围 | 所见与本阶段边界 |
| --- | --- |
| 安装与验收 | 已有收据、运行身份、私有目录、维护锁、各级时长和暂停确认。标准 bench 只显式追踪 Edge 用户单元，独立采集器和证据 ZIP 缺统一多源核对。 |
| 物理记录 | GNSS、CRSF、MAVLink、Remote ID 独立记录；有原始同步及索引水位、封存、保护与恢复。现有启动报告以单调时钟和启动 ID 判定，自动收集仅覆盖串口。 |
| MQTT | Paho 和 Mosquitto 已用 mTLS，证书 CN、跨节点主题限制、报文大小限制和禁用 retained。开发证书属于隔离临时环境；当前常规 Broker 配置未绑定 CRL，须区分 ACL 禁用与证书撤销。 |
| 中心实时与历史 | Ingest 尚以 512 项 FIFO 处理可替代状态，满时拒绝新到项。Store 已围栏世代和序列；重要确认独占队列，EdgeArchive 独占接收队列和 ACK。发送侧 clean session 不会撤销 TCP 字节。 |
| 验收与下一步 | 优先补只读计划、配置/运行绑定、原始水位、证书诊断与普通 IP 弱网回归。复用既有工作区、SITL/媒体和双架构流程。三台板卡的串口、BLE、无登录重启、断电、桌面媒体、SD/SSD 和 24/72 小时均为 NOT_RUN。 |

[8.4 Preview](https://github.com/darkblue/OpenFieldNet/releases/tag/v0.8.4-preview.1) · [原生基线构建](https://github.com/darkblue/OpenFieldNet/actions/runs/50561403257)
