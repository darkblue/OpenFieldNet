# OpenFieldNet

[English README](README.md)

OpenFieldNet 是面向民用移动机器人的云端观测与仿真平台，采用 Apache-2.0 许可证。平台支持 MQTT 5 遥测、独立地面站观测、历史审阅和可选 Linux 边缘记录器。默认演示使用合成数据，操作仅对隔离的仿真设备生效。真实设备适配器保持只读，默认禁用。

[架构](docs/architecture/overview.md) · [遥测协议](docs/protocol/v1.md) · [验证记录](docs/verification.md) · [已知问题](KNOWN_ISSUES.md) · [许可证](LICENSE)

## 当前版本与下载

- **开发候选**为 Edge `0.8.6`、阶段 8.6，增加只读链路健康视图。阶段 8.5 引入硬件验收。可用 `ofn-edge bench plan` 盘点设备，用 `ofn-edge bench verify --source evidence.zip` 离线校验证据。板卡、无线、断电及长测需要独立的实机证据。[阶段验收报告](docs/reviews/phase-08-5-review.md) · [树莓派现场清单](docs/deployment/phase-08-5-hardware-acceptance.zh-CN.md)
- **最新公开预览**为 [`v0.8.5-preview.1`](https://github.com/darkblue/OpenFieldNet/releases/tag/v0.8.5-preview.1)。[全部发布版本](https://github.com/darkblue/OpenFieldNet/releases) · [原生 CI 制品](https://github.com/darkblue/OpenFieldNet/actions/workflows/phase-06-edge.yml)

选择 **树莓派 ARM64** 或 **Linux AMD64** 对应的 `ofn-install` ZIP，安装前核验摘要。公开预览版未签名。[下载和校验](docs/deployment/release-download.zh-CN.md) · [安装和迁移](docs/deployment/edge-install-quickstart.zh-CN.md) · [升级中断恢复](docs/deployment/edge-update-recovery.zh-CN.md)

更早的公开预览由新到旧排列：

| 预览版 | 对应功能 |
| --- | --- |
| [`v0.8.4-preview.1`](https://github.com/darkblue/OpenFieldNet/releases/tag/v0.8.4-preview.1) | Remote ID 观测 |
| [`v0.8.3-preview.1`](https://github.com/darkblue/OpenFieldNet/releases/tag/v0.8.3-preview.1) | 历史数据生命周期与无人值守记录 |
| [`v0.8.0-preview.2`](https://github.com/darkblue/OpenFieldNet/releases/tag/v0.8.0-preview.2) | GNSS 主线集成 |
| [`v0.8.0-preview.1`](https://github.com/darkblue/OpenFieldNet/releases/tag/v0.8.0-preview.1) | 标准化边缘部署，早于 GNSS 集成 |

同为 `0.8.0` 的构建可用 `ofn-edge --build-info` 核对构建 ID 与功能清单，并单独确认运行服务的构建身份。[版本管理](docs/architecture/version-management.md)

## 运行演示

使用仓库提供的 Dev Container，或在 Linux 环境准备 Python 3.12、uv、Node.js 22.12+ 或 24、Make、OpenSSL 和 Docker Compose v2。

```sh
make demo
make viewer
```

打开 3000 端口的私有预览，用生成的令牌登录。默认地图显示三架仿真无人机、两个固定站和一个移动站。用 `make operator` 获取独立的仿真巡视与故障实验凭据。服务默认监听回环地址。若经过认证的 HTTPS 代理需要服务监听所有地址，可运行 `OFN_BIND=0.0.0.0 OFN_SECURE_COOKIE=1 make demo`。Broker 和数据库留在 Compose 网络内。

| 命令 | 用途 |
| --- | --- |
| `make bootstrap` | 准备本地凭据并安装锁定的开发依赖 |
| `make dev` | 启动演示和 Vite 开发服务器 |
| `make test`、`make lint`、`make build` | 执行 Python 测试、源码检查、前端与 OCI 镜像构建 |
| `make e2e` | 在 `apps/dashboard` 安装 Playwright Chromium 后，对运行中的演示执行浏览器测试 |
| `docker compose down` | 停止演示并保留命名卷 |

## 工作区与部署指南

| 入口 | 用途 |
| --- | --- |
| `make sitl` 或 `make ardupilot` | 启用可选的 PX4 SIH 或 ArduCopter，查看独立站点观测。[SITL 部署](docs/architecture/multi-sitl.md) · [动态站点](docs/architecture/dynamic-stations.md) |
| `make review` | 启用飞行审阅、日志导入、地面轨迹对比及有界导出。[飞行审阅](docs/deployment/flight-review.zh-CN.md) · [导出手册](docs/deployment/history-export.zh-CN.md) · [车载试验报告](docs/reviews/phase-07-5-ground-review.md) |
| `make media` 或 `make media-srt` | 启用可选 MediaMTX 配置，通过独立媒体通道传输视频。[媒体架构](docs/architecture/media.md) |
| `make communication-lab` | 复现合成网络与事务证据。[通信测量口径](docs/architecture/communication-observability.md) |
| 独立 `ofn-edge` | 离线记录与边缘部署。[Linux 安装](docs/deployment/edge-linux.md) · [树莓派配置](docs/deployment/raspberry-pi.md) · [多协议台架](docs/deployment/multi-protocol-bench.zh-CN.md) |

节点配置在 `configs/nodes/`，可复现场景在 `configs/scenarios/`。Python 工作区分为协议、传输、模拟器、中心和边缘组件，React 与 MapLibre 仪表盘位于 `apps/dashboard/`。[开发规范](AGENTS.md) · [测试及发布门槛](docs/development-ci.zh-CN.md)

## 开发阶段记录

按阶段由新到旧排列。边缘版本列仅填写对应的独立软件版本，详细变更见 [CHANGELOG](CHANGELOG.md)。

| 阶段 | 边缘版本 | 内容与验收记录 |
| --- | --- | --- |
| 8.6 | 0.8.6 | [只读链路健康](docs/reviews/phase-08-6-review.md)。分别记录采集器、IP 接入、服务可达及媒体证据。 |
| 8.5 | 0.8.5 | [实机验收与遥测可靠性](docs/reviews/phase-08-5-review.md)。增加只读采集器盘点、证据 ZIP 核验、队列拥塞下的最新快照处理和 TLS 诊断。 |
| 8.4 | 0.8.4 | [Remote ID 观测](docs/reviews/phase-08-4-review.md)。增加可选 BLE 被动采集、经过隐私过滤的历史观测和独立的合成交通实验。 |
| 8.3.1 | — | [测试分层与 CI 效率](docs/reviews/phase-08-3-1-ci-audit.md)。划分快速测试、集成测试、定期检查和发布验证，保留原生构建门槛。 |
| 8.3 | 0.8.3 | [历史数据与无人值守记录](docs/reviews/phase-08-3-review.md)。增加数据中心、可验证归档、批量写入、受保护的保留策略和开机记录证据。 |
| 8.2 | 0.8.2 | [多协议统一观测](docs/reviews/phase-08-2-review.md)。增加独立 MAVLink 记录，统一 GNSS、CRSF 和 MAVLink 的诊断与历史审阅。 |
| 8.1 | 0.8.1 | [CRSF 被动观测](docs/reviews/phase-08-1-review.md)。增加可选只收记录、Linux 波特率回读、本地历史及恢复。 |
| 8.0.1 | 0.8.0 | [GNSS 主线集成](docs/reviews/phase-08-0-1-review.md)。将被动 GNSS 记录器纳入经过验证的原生预览安装包。 |
| 8.0 | 0.8.0 | [GNSS 被动采集](docs/reviews/phase-08-review.md)。增加 NMEA 与 UBX 采集、时间证据、可恢复分卷和 GNSS 离线审阅。 |
| 7.8.3 | 0.8.0 | [可验证的预览发布](docs/reviews/phase-07-8-3-review.md)。增加双架构发布核验、草稿恢复和双语发布说明。 |
| 7.8.2 | 0.8.0 | [标准化边缘部署](docs/reviews/phase-07-8-2-review.md)。统一用户安装路径、服务实例、旧安装规范化和台架证据。 |
| 7.8.1 | 0.7.9 | [安装程序可靠性](docs/reviews/phase-07-8-1-review.md)。增加单架构安装套件、状态目录核验和缺少收据时的迁移。 |
| 7.8 | 0.7.8 | [边缘发布与维护](docs/reviews/phase-07-8-review.md)。增加本地升级流程、健康检查、备份和回滚。 |
| 7.7 | 0.7.7 | [构建身份与地面试验监视](docs/reviews/phase-07-7-review.md)。增加版本化制品、构建收据、硬件验收、跨卷回放和观看端视频叠加。 |
| 7.6 | — | [证据记录与时间依据](docs/reviews/phase-07-6-review.md)。增加原件封存、有界分卷、GNSS 与飞控日志扩展和时钟诊断。 |
| 7.5 | — | [综合台架与地面移动](docs/reviews/phase-07-5-review.md)。增加三节点台架证据、历史轨迹对照及有界导出。 |
| 7.4 | — | [多路径通信与事务证据](docs/reviews/phase-07-4-review.md)。增加合成网络、事务一致性、覆盖证据及延迟实验。 |
| 7.3 | — | [仿真输入与综合回放](docs/reviews/phase-07-3-review.md)。增加手柄检查、Xbox 1708 验收流程及统一历史回放。 |
| 7.2 | — | [树莓派台架验收](docs/reviews/phase-07-2-review.md)。增加分级板卡证据、持续运行检查和明确的实机验收状态。 |
| 7.1 | — | [硬件准备与运行可靠性](docs/reviews/phase-07-1-review.md)。增加树莓派参考配置、离线安装和运行诊断。 |
| 6 | — | [独立 Linux 边缘运行时](docs/reviews/phase-06-review.md)。增加独立机器人及站点边缘运行时，支持本地 SQLite、systemd 部署与 ARM64 原生构建。 |
| 5.2 | — | [动态地面站管理](docs/reviews/phase-52-review.md)。增加独立站点生命周期、本地积压恢复和拓扑历史。 |
| 5.1 | — | [多地面站与离线审阅](docs/reviews/phase-51-review.md)。在 PX4 基础上增加 ArduCopter、独立接收证据、飞控日志审阅和场景配准。 |
| 5 | — | [异构遥测与独立媒体](docs/reviews/phase-05-review.md)。增加可选 Zenoh 实验和独立的 MediaMTX 视频通道，使用 WebRTC、RTSP 或 SRT。 |
| 4 | — | [PX4 SIH 与 MAVLink](docs/reviews/phase-04-sitl.md)。增加隔离软件在环遥测、原始 MAVLink 传输及只读地面站网关。 |
| 3 | — | [可复现实验](docs/reviews/phase-03-implementation.md)。增加固定种子的场景、网络与导航完整性诊断及证据导出。 |
| 2 | — | [分布式仿真与研究工具](docs/reviews/phase-02-progress.md)。增加独立仿真节点、本地日志和研究工作区。 |
| 1 | — | [云端平台基础](docs/reviews/phase-01-review.md)。建立首套端到端 MQTT 遥测、中心 API、合成地图和隔离仿真操作台。 |
