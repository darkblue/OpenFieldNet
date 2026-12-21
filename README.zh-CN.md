# OpenFieldNet

[Remote ID 台架部署与历史观测](docs/deployment/remoteid-raspberry-pi.zh-CN.md) · [Phase 8.4 验收](docs/reviews/phase-08-4-review.md)

Phase 8.2 提供独立 MAVLink 记录、统一观测和本地历史回放。[树莓派台架](docs/deployment/multi-protocol-bench.zh-CN.md)

Phase 8.1 提供可选 CRSF 被动记录和本地历史查看。[树莓派实机验收](docs/deployment/crsf-raspberry-pi.zh-CN.md)。

**Phase 8.0.1** 将被动 GNSS 记录器纳入原生离线包。历史 preview.1 不含完整功能。用构建 ID 和功能清单区分同为 0.8.0 的软件。[安装](docs/deployment/edge-install-quickstart.zh-CN.md) · [自检](docs/deployment/gnss-selftest.zh-CN.md) · [无人值守记录](docs/deployment/gnss-auto-recording.zh-CN.md) · [恢复](docs/deployment/gnss-recovery.zh-CN.md)

## 下载 OpenFieldNet Edge

[全部发布版本](https://github.com/darkblue/OpenFieldNet/releases) · [开发预览](https://github.com/darkblue/OpenFieldNet/releases?q=preview) · [最新正式版（发布后可用）](https://github.com/darkblue/OpenFieldNet/releases/latest)

只需一个对应架构的 **ofn-install** ZIP。[树莓派 ARM64](docs/deployment/release-download.zh-CN.md#arm64) · [Linux AMD64](docs/deployment/release-download.zh-CN.md#amd64) · [源代码](docs/deployment/release-download.zh-CN.md#source) · [历史恢复和回滚](docs/deployment/edge-update-recovery.zh-CN.md)

预览版未经正式签名，仅供测试。尚无正式版时 Latest 可能返回 404。[临时 CI 制品](https://github.com/darkblue/OpenFieldNet/actions/workflows/phase-06-edge.yml) · [维护者发布手册](docs/deployment/automated-release.zh-CN.md)

## Edge 0.7.9 · Phase 7.8.1

[单包安装、迁移与验收](docs/deployment/edge-install-quickstart.zh-CN.md) · [维护报告](docs/reviews/phase-07-8-1-review.md)

## Edge 0.7.8 历史记录

[统一发布入口](docs/deployment/edge-release-management.zh-CN.md) · [树莓派安装升级](docs/deployment/edge-update-client.zh-CN.md) · [中断恢复](docs/deployment/edge-update-recovery.zh-CN.md)。旧版本链接仅供历史溯源。

## 边缘候选版本 0.7.7

参阅[安装、比较及回滚](docs/deployment/edge-upgrade-rollback.zh-CN.md)。新进程的版本不能代表已启动的服务。请在验收中心分别核对安装与运行构建。

## Phase 7.7 地面试验监视与综合验收

在独立开发目录依次运行 make demo 和 make review。Ground Test Monitor 可只读观察三个本地挂载的记录目录、独立服务采样和视频。Viewer OSD 可关闭。进入 Hardware Acceptance Center 核对证据，在 Flight Review 选择 Series 跨卷回放。

[候选包和验证范围](docs/reviews/phase-07-7-review.md) · [三台树莓派](docs/deployment/phase-07-7-hardware-acceptance.zh-CN.md) · [USB 摄像头](docs/deployment/phase-07-7-camera.zh-CN.md)

## Phase 7.6 只读记录与历史分析

从[三板记录手册](docs/deployment/phase-07-6-data-recorder.zh-CN.md)开始，了解如何封存原件、分卷导入和查看各自的时钟。另见[固定台架授时](docs/deployment/time-reference-bench.zh-CN.md)、[Windows 历史复核](docs/deployment/phase-07-6-windows-review.zh-CN.md)和[研发报告](docs/reviews/phase-07-6-review.md)。

## Phase 7.5 地面历史分析

在独立演示环境依次运行 `make demo`、`make review`，用 `make operator` 显示的凭据登录。打开 Flight Review → Ground Test Review → 载入两组合成轨迹。点击地图和事件定位时间，勾选对照记录，按会话导出证据包。

[三节点车载手册](docs/deployment/phase-07-5-ground-mobility-test.zh-CN.md) · [导出与第三方复核](docs/deployment/history-export.zh-CN.md) · [实测结果](docs/reviews/phase-07-5-ground-review.md)

民用机器人仿真观测平台，Apache-2.0。第一阶段在同一张离线地图上显示三架虚拟无人机、两个固定地面站及一个移动地面站。点击图标或列表可查看源身份、采集龄、链路、位置与不确定度。

## 模拟操作台

运行 `make operator` 获取模拟操作令牌，登录或选择页面顶部的“切换身份”。选中虚拟无人机后，可启动、暂停、结束巡视，切换常速和慢速，或注入链路、位置与时钟故障。最近操作记录显示操作者、请求 ID、时间和模拟器确认。连接恢复后仍保持安全暂停，需要先解除告警，再显式启动。查看者继续使用 `make viewer`。

[模拟操作协议、具名账号及授权配置](docs/protocol/simulation.md)

## 云端启动

在本分支根目录使用提供的 Dev Container，或准备 Python 3.12、uv、Node 22.12+/24、GNU Make、OpenSSL 和 Docker Compose v2。构建及运行需要可用的容器存储，VFS 驱动会为每个容器复制镜像层。

```sh
make demo
make viewer
```

在 Codespaces 或云开发环境将 **3000** 作为私有 HTTP 预览端口，打开平台提供的 HTTPS 链接，使用终端显示的令牌登录。默认绑定 127.0.0.1。需要监听所有接口的受认证云预览使用 `OFN_BIND=0.0.0.0 OFN_SECURE_COOKIE=1 make demo`。Web、API 和 WebSocket 共用入口。宿主机上没有数据库或 broker 转发端口。令牌和短期开发证书保存在忽略目录及 .env，请在终端内查看令牌。

| 命令 | 用途 |
|---|---|
| make bootstrap | 生成本地凭据，安装锁定的开发依赖 |
| make build | 构建前端静态资源及后端、Web OCI 镜像 |
| make demo | 构建并等待八个 Compose 服务健康 |
| make dev | 启动完整演示及 Vite 热更新开发服务（5173） |
| make test / make lint | Python 单元和服务集成测试 / Ruff、mypy、TypeScript |
| make e2e | 在运行的演示上执行 Chromium 浏览器验收 |
| make viewer | 在本地终端查看本次演示令牌 |
| docker compose down | 停止演示并保留卷 |

浏览器测试第一次运行前在 apps/dashboard 中运行 `npx playwright install --with-deps chromium`，已有兼容浏览器时可设置 CHROMIUM_PATH。性能采样使用 `uv run --all-packages python scripts/benchmark.py`。检查服务可用 `docker compose ps` 和 `docker compose logs api`。

## 目录

| 路径 | 职责 |
|---|---|
| apps/center_api | FastAPI 认证、MQTT 消费、有界队列、事件存储、实时投影、WebSocket 和指标 |
| apps/simulator | 三个虚拟飞行器及三个独立站点进程的轨迹、身份和本地日志 |
| apps/dashboard | React、TypeScript、离线 MapLibre 地图和 Playwright |
| packages/protocol、packages/transport | 以 Pydantic 定义的 v1 消息契约和 MQTT 5 TLS 适配器 |
| configs、deployments | Mosquitto ACL、OCI 镜像、Nginx 和 Alembic 迁移 |
| tests、scripts | 服务测试、证书初始化、授权探针和负载测量 |
| docs、.github、.devcontainer | 架构与协议、ADR、安全边界、CI 和云端开发配置 |

总体任务见 [CODEX_PROMPT.md](CODEX_PROMPT.md)，长期规范见 [AGENTS.md](AGENTS.md)。[架构](docs/architecture/overview.md) · [数据字典](docs/protocol/v1.md) · [威胁模型](docs/safety/threat-model.md) · [验证记录](docs/verification.md) · [下一阶段](docs/roadmap/next.md)。

## 研究工作区

默认 Compose 启动独立机器人、站点和仿真控制器。节点参数在 `configs/nodes/`，实验示例在 `configs/scenarios/`。从网页的 Simulation Lab 可推进并导出确定性实验。离线亦可运行：

```sh
uv run --locked --all-packages python -m ofn_simulator.scenario configs/scenarios/intermittent-link.json --output /tmp/openfieldnet-scenario.json
```

[第一阶段代码审计](docs/reviews/phase-01-review.md) · [第二阶段交付与实测](docs/reviews/phase-02-progress.md)

## 第三阶段实验管理

在 Simulation Lab 载入标准场景、启动并推进逻辑时钟。实验历史支持复制、比较、JSON 和 CSV 导出。Network Lab 使用同一虚拟时钟统计通信质量。Navigation Lab 在实验详情中显示真实值、设备上报和独立站点证据。中心的实时 Operations 只使用观测。

```sh
uv run --locked --all-packages python scripts/run_phase_03_scenarios.py --output /tmp/openfieldnet-scenarios.json
```

[实施报告和云端启动](docs/reviews/phase-03-implementation.md) · [已知问题](KNOWN_ISSUES.md) · [S01–S12 场景](configs/scenarios/phase-03/README.md)

## 第四阶段 · PX4 SIH 与 MAVLink

可选 SITL 模式向中心和独立地面站网关传送原始 MAVLink，由 **MAVLink Inspector** 展示实际接收的遥测和历史回放。默认 `make demo` 仍运行轻量 Python 仿真。

```sh
make sitl
```

通过私有 3000 HTTP 预览访问，使用 `make viewer` 生成的查看令牌。SITL 的 UDP 入口及地面站监听端口仅用于隔离网络中的进程。[架构与日志导出](docs/architecture/sitl.md) · [协议性能实测](docs/reviews/phase-04-protocol-performance.md)

## 第五阶段 · 异构通信与独立视频

运行 `make media` 启用 MediaMTX / FFmpeg，登录后进 **Live Video** 查看实际 WebRTC 合成画面。浏览器需能到达配置的 ICE 地址。**Protocol Lab** 展示已执行的协议结果。遥测默认仍用 MQTT，Zenoh 和 UDP/TCP 参考实验独立运行。

[媒体部署](docs/architecture/media.md) · [通信架构与 Zenoh 实验](docs/architecture/transport.md) · [实测](docs/benchmarks/phase-05/README.md)

可用 `make media-srt` 启用独立的加密 SRT 输入。浏览器仍使用 WebRTC 播放。

### 5.1 阶段 · 多地面站与离线审阅

在 AMD64 Linux 使用 `make ardupilot` 启动 ArduCopter SITL 和三站接收账本，使用 `make sitl` 启动已有 PX4 SIH。在 MAVLink Inspector 选择后端，在 Station Observation 检查各站原始接收来源。使用 `make review` 启用离线日志导入、CSV、时间锚点及合成场景配准。视频继续通过独立的媒体服务运行。

[架构与启动说明](docs/architecture/multi-sitl.md) · [兼容矩阵](docs/deployment/mission-planner-acceptance.md) · [集成验收](docs/reviews/phase-51-review.md)

### 5.2 阶段 · 动态地面站

执行 `make ardupilot` 后，可用 `python3 scripts/station_lab.py join station-lab-road --kind vehicle` 在仿真运行时加入站点。在 **Dynamic Topology** 查看实时状态、证据来源、最后已知位置与生命周期历史。实验 CLI 支持模拟中断与本地缓存检查。[启动方式和协议](docs/architecture/dynamic-stations.md)

### 第六阶段 · 独立 Linux 边缘运行时

使用 docker compose -f compose.edge.yaml up --build 启动离线 Mock 边缘机器人，也可安装独立 ofn-edge wheel。站点镜像复用既有 MQTT 成员管理与共享 SQLite 日志。[Linux 安装与升级](docs/deployment/edge-linux.md) · [站点配置](docs/deployment/station-profiles.md)

树莓派参考部署使用 Raspberry Pi OS Lite 64-bit。3B 从 Lite 开始，4B 可使用 Standard 或 Extended。同一套软件可通过配置切换机器人或不同地面站角色。[树莓派安装包与验收](docs/deployment/raspberry-pi.md)

### Phase 7.1 边缘安装与验收

树莓派参考配置、ARM64 离线包、边缘诊断与五级验收工具见 [参考部署](docs/deployment/raspberry-pi.md)、[试验报告](docs/reviews/phase-07-1-review.md) 和 [Phase 7.2 台架计划](docs/deployment/phase-07-hardware-bench.md)。

### 仿真输入与综合回放

Controller Inspector 提供本地手柄检查和经授权的 Python 虚拟单步。Flight Review 提供合成轨迹、站点历史、事件、曲线和同步录像。使用 make review 启用 ULog、DataFlash、TLog 与授权历史录像的导入工作区。[中文操作手册](docs/deployment/flight-review.zh-CN.md)

Xbox Wireless Controller 1708 是首个物理参考设备。Controller Inspector 支持同时检测多设备、按浏览器标准映射展示双摇杆与模拟扳机，并记录校准范围。归档实验可在 Flight Review 中查看输入曲线。[Windows 实机验收](docs/deployment/xbox-1708-acceptance.zh-CN.md)

### Phase 7.4 · 多路径通信与事务一致性

用 `make communication-lab` 重新生成合成遥测、虚拟计数器和 SQLite 延迟报告。Dashboard 提供 **Command Consistency Lab**、**Communication Quality**、**Coverage Lab** 及 **Latency & Deadline Lab**，实验可以在 **Flight Review** 中只读回放。[架构与测量口径](docs/architecture/communication-observability.md) · [验收报告](docs/reviews/phase-07-4-review.md) · [树莓派局域网操作手册](docs/deployment/phase-07-4-network-bench.zh-CN.md)

## Phase 8.3 历史数据与无人值守记录

参阅[树莓派操作手册](docs/deployment/edge-history-lifecycle.zh-CN.md)，了解多协议只读开机记录、可验证归档、清理预演及授权循环保留。

[测试、CI 和发布门槛](docs/development-ci.zh-CN.md)

### Phase 8.5 实机验收

使用 `ofn-edge bench plan` 查看只读台架清单，用 `ofn-edge bench verify --source evidence.zip` 离线核验证据。原生 Linux 软件测试、板卡实测和人工物理科目单独记录。见[树莓派验收清单](docs/deployment/phase-08-5-hardware-acceptance.zh-CN.md)。
