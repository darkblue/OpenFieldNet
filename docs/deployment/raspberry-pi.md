# Raspberry Pi OS Lite 64-bit 参考部署

> 0.7.8 请先使用[统一发布索引](edge-release-management.zh-CN.md)和[本地安装更新手册](edge-update-client.zh-CN.md)。以下旧版本和制品名称只用于历史复核。不要中断进行中的实验。

当前操作入口为 [Phase 7.2 中文安装手册](raspberry-pi-quickstart.zh-CN.md) 和 [逐级验收命令](phase-07-hardware-bench.md)。下文保留 Phase 7.1 参考说明。

两台参考设备都使用 Raspberry Pi OS Lite 64-bit，运行相同的 aarch64 软件包。角色通过配置选定，在任一设备上均可生成 Robot、Fixed Station、Vehicle Station、Vessel Station 及 Portable Station。PostgreSQL、Dashboard 和大型 SITL 继续在云端运行。

| 参考机 | 初始配置 | 台架验收 |
| --- | --- | --- |
| Raspberry Pi 3 Model B，1 GB | Lite。只读设备诊断、SQLite、本地观测、MQTT Station Agent。需要时加装可选 Zenoh SDK。省略视频和大型依赖。 | 连续运行 24 小时。核心单个 Agent RSS 峰值目标不超过 150 MB，核心服务 cgroup 内存合计峰值不超过 350 MB。 |
| Raspberry Pi 4 Model B，8 GB | Standard 适合基础 Robot、Station、MQTT、SQLite 和只读 MAVLink/GNSS。Extended 追加可选本地 Mosquitto、UVC、FFmpeg/GStreamer、MediaMTX、WebRTC 及 USB SSD。 | 连续运行 72 小时，分别保存 Agent、SQLite 存储、broker、媒体服务与温度数据。独立运行 systemd 和 Docker 版本并记录配置。 |

## 安装与配置

从本次原生 ARM64 CI 下载 `ofn-edge-arm64`，在解压后的 `pi-arm64` 目录使用随包脚本和配置。软件包需要 ARM64 Raspberry Pi OS Lite 和独立的 Python 3.12。系统 Python 版本随镜像发行版变化，可以通过用户级 uv 安装 Python 3.12。网络隔离前先准备 Python；wheel 的安装与回滚可离线执行。

    # 在包目录中运行。启动安装前核对 release.json 的 Git SHA。
    uv python install 3.12
    uv run --no-project --python 3.12 python scripts/edge_install.py verify --bundle .
    uv run --no-project --python 3.12 python scripts/edge_pi_config.py --preset lite --role fixed-station --id station-lab-pi3 --state ~/.local/state/ofn-pi --output ~/.config/openfieldnet/edge.toml
    uv run --no-project --python 3.12 python scripts/edge_install.py --config ~/.config/openfieldnet/edge.toml install --bundle . --features station
    ~/.local/share/openfieldnet-edge/current/bin/ofn-edge --config ~/.config/openfieldnet/edge.toml validate

`release.json` 将包版本、Git 提交、架构及 wheel 的 SHA-256 绑定到同一次 CI。下载时核对 GitHub Actions 运行的提交 SHA 和产物摘要。校验摘要用于检测损坏；当前包标记 `UNSIGNED`。生产签名与自动发布尚未启用。角色可切换，切换时使用独立配置和适合各自权限的身份。`--features core` 安装单轮最小 Agent；`station` 额外安装 MQTT、完整性和 MAVLink 组件；`zenoh` 追加可选 Zenoh SDK。MQTT 仍提供成员及历史确认。升级使用新包再次运行 install，回滚执行同一脚本的 rollback，卸载卸掉软件发布目录与激活链接，状态目录由用户保留。

普通本地角色由 ofn-edge 读取 TOML。连接 Phase 5.2 的独立 MQTT 站点使用注册证书和真实站点身份 JSON，配置示例位于 `configs/edge/raspberry-pi/station.env.example`。站点用户单元使用独立前缀中的 venv；可将模板中的程序路径调整为离线安装器产物的绝对路径。部署人员自行复制到用户 systemd 并启用；确认用户会话和存储路径后再启动。Pi 4B 可设置 Standard 或 Extended，USB SSD 由管理员预先挂载。

    uv run --no-project --python 3.12 python scripts/edge_install.py --config ~/.config/openfieldnet/edge.toml preflight --storage ~/.local/state --bundle . --program ~/.local/share/openfieldnet-edge/current/bin/ofn-edge

预检检查架构、系统、内存、空间、普通用户权限、依赖 wheel、配置及所选设备权限。空间不足先检查目标分区；选中的设备拒绝访问时由台架管理员审批读取权限。对于普通 USB GNSS，显式设置 `hardware.serial = "/dev/ttyUSB0"` 和 `hardware.serial_protocol = "nmea"`。仅接收标准 GGA 记录，保留原始字节、定位状态、卫星数和 MSL 基准；接收器只提供 UTC 日内时间时保留完整日期未知。MAVLink 选择 `"mavlink"`。可设 `hardware.camera = "/dev/video0"` 查询 UVC 格式、分辨率和帧率。编码和播放使用独立媒体栈。诊断仅使用回环和私密令牌。

## 分级台架采样

在实际参考机上启动所需服务后运行。所有输入为操作者显式选择的用户服务、容器或 PID。每个服务独立 cgroup，并为 SQLite 指定实际状态目录。四类服务分轮次记录；包括基线、broker、媒体和联合负载。记录 Raspberry Pi OS Lite 镜像发行版本、CPU 调频策略、物理 SSD、温度环境与服务版本。

    python3 scripts/edge_pi_bench.py --reference 3B --unit station=ofn-edge-station.service --storage ~/.local/state/ofn-pi --output pi3-24h.jsonl
    python3 scripts/edge_pi_bench.py --reference 4B --unit robot=ofn-edge.service --unit station=ofn-edge-station.service --container broker=ofn-broker --container media=ofn-media --storage /mnt/edge-ssd/ofn --output pi4-72h.jsonl

脚本写入 JSONL 环境、定时采样和摘要。完整试验会核对板型、aarch64、系统标记和可见内存范围，区分 4B 的 8 GB 与低容量版本。记录主进程 RSS、CPU、I/O、各服务 cgroup 内存、温度与文件系统用量。SQLite 在 Agent 内运行，边缘数据库文件和 WAL 的增长另用部署目录比较。共享 cgroup、进程观测缺失或进程重启使持续运行验收不完整。云端使用 --smoke-seconds 验证采样流程，结果不会标为实机完成。完整板卡成绩待连接两台设备并执行上述时长后填写。

[Linux 部署](edge-linux.md) · [下一阶段台架](phase-07-hardware-bench.md)

[当前边缘工作流产物](https://github.com/darkblue/OpenFieldNet/actions/workflows/phase-06-edge.yml) · [Phase 06 历史包](https://github.com/darkblue/OpenFieldNet/actions/runs/48579308815/artifacts/16421665813)

Level 0 使用 `--level 0 --bundle . --config … --program …`；Level 1 在服务启动后加 `--unit` 或 `--container` 检查正在运行的主进程和已安装程序。Level 2 使用 `--diagnostics-url http://127.0.0.1:PORT --token-file PATH` 检查指定外设证据。意外出现设备权限禁止或无数据时保留 BLOCKED。Level 3 使用 `--short-seconds 300` 采样。Level 4 是默认值，需要 24／72 小时。对独立站点数据库可额外指定 `--database station=/path/to/station.db`。每次用新的输出文件，脚本同时生成同名 Markdown。实际试验请记录包、配置、设备型号和服务配置。实物插拔、功耗、USB SSD 和实际视频由操作者按 [Phase 7.2 计划](phase-07-hardware-bench.md) 单列。

候选 0.1.0 已通过原生离线安装。解压的 `pi-arm64` 目录可直接按本文执行。[Phase 7.1 ARM64 安装包](https://github.com/darkblue/OpenFieldNet/actions/runs/48675808859/artifacts/16468134245)
