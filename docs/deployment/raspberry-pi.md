# Raspberry Pi OS Lite 64-bit 参考部署

两台参考设备都使用 Raspberry Pi OS Lite 64-bit，运行相同的 aarch64 软件包。角色通过配置选定，在任一设备上均可生成 Robot、Fixed Station、Vehicle Station、Vessel Station 及 Portable Station。PostgreSQL、Dashboard 和大型 SITL 继续在云端运行。

| 参考机 | 初始配置 | 台架验收 |
| --- | --- | --- |
| Raspberry Pi 3 Model B，1 GB | Lite。只读设备诊断、SQLite、本地观测、MQTT Station Agent。需要时加装可选 Zenoh SDK。省略视频和大型依赖。 | 连续运行 24 小时。核心单个 Agent RSS 峰值目标不超过 150 MB，核心服务 cgroup 内存合计峰值不超过 350 MB。 |
| Raspberry Pi 4 Model B，8 GB | Standard 适合基础 Robot、Station、MQTT、SQLite 和只读 MAVLink/GNSS。Extended 追加可选本地 Mosquitto、UVC、FFmpeg/GStreamer、MediaMTX、WebRTC 及 USB SSD。 | 连续运行 72 小时，分别保存 Agent、SQLite 存储、broker、媒体服务与温度数据。独立运行 systemd 和 Docker 版本并记录配置。 |

## 安装与配置

使用 ARM64 CI 的 ofn-edge-arm64 artifact 中的 pi-arm64 wheelhouse。该包已在原生 aarch64 runner 进行关闭包索引的完整安装，并实际导入 Paho、Zenoh、pymavlink 与 SQLite。Raspberry Pi OS 自带 Python 版本因镜像发行版而异。本项目使用 Python 3.12，可通过用户级 uv 获取，不改系统解释器。使用可信渠道获得校验清单后，在 wheelhouse 中执行 sha256sum -c SHA256SUMS。最小 wheel 可按 Linux 部署文档安装；有 MQTT/Zenoh 需求时在专用 Python 3.12 环境使用完整离线 wheelhouse。

    uv python install 3.12
    uv venv --python 3.12 ~/.local/share/openfieldnet-station/.venv
    uv pip install --python ~/.local/share/openfieldnet-station/.venv/bin/python --no-index --find-links /path/to/pi-arm64 'ofn-edge[network,integrity]' ofn-mavlink
    python3 scripts/edge_pi_config.py --preset lite --role fixed-station --id station-lab-pi3 --state ~/.local/state/ofn-pi --output ~/.config/openfieldnet/edge.toml

按需追加 'ofn-transport[zenoh]' 以装 SDK。MQTT 仍服务于中心成员注册及确认，Zenoh 的实际自动化项目为独立传输和存在实验。普通本地角色使用 ofn-edge 读取 TOML。参加 Phase 5.2 组网的站点使用单独的认证身份 JSON 和 ofn-edge-station.service，变量示例见 configs/edge/raspberry-pi/station.env.example。先由实验管理者签发站点证书及注册；保持观测和回传权限分离。

4B 可改用 --preset standard 或 --preset extended，在配置中显式选择磁盘、可读 tty 和媒体源。串口被台架预先配置后设置 hardware.serial 和 hardware.serial_protocol = "mavlink"，使用已装 ofn-mavlink 的环境；默认仅读字节或做设备发现。UVC 初期做枚举，实际编码、码率与 WebRTC 使用现有独立媒体栈。带 GNSS 的串口适配请先核对厂家协议，非 MAVLink GNSS 的实时测量解析仍需台架工作。远程诊断默认关闭，启用后使用回环与私密令牌。切换角色使用新的配置与适用身份，避免覆盖仍需保留的旧日志。

普通用户安装 systemd 单元，也可使用独立的机器人或站点容器。Pi 3B 优先用户服务；Pi 4B 的 USB SSD 状态目录需由系统管理员预先挂载并设为本地账号可读写。软件安装器和监控脚本不分区、不重新挂载存储、不加入设备权限组。

## 台架采样

在实际参考机上启动所需服务后运行。所有输入为操作者显式选择的用户服务、容器或 PID。每个服务独立 cgroup，并为 SQLite 指定实际状态目录。四类服务分轮次记录；包括基线、broker、媒体和联合负载。记录 Raspberry Pi OS Lite 镜像发行版本、CPU 调频策略、物理 SSD、温度环境与服务版本。

    python3 scripts/edge_pi_bench.py --reference 3B --unit station=ofn-edge-station.service --storage ~/.local/state/ofn-pi --output pi3-24h.jsonl
    python3 scripts/edge_pi_bench.py --reference 4B --unit robot=ofn-edge.service --unit station=ofn-edge-station.service --container broker=ofn-broker --container media=ofn-media --storage /mnt/edge-ssd/ofn --output pi4-72h.jsonl

脚本写入 JSONL 环境、定时采样和摘要。完整试验会核对板型、aarch64、系统标记和可见内存范围，区分 4B 的 8 GB 与低容量版本。记录主进程 RSS、CPU、I/O、各服务 cgroup 内存、温度与文件系统用量。SQLite 在 Agent 内运行，边缘数据库文件和 WAL 的增长另用部署目录比较。共享 cgroup、进程观测缺失或进程重启使持续运行验收不完整。云端使用 --smoke-seconds 验证采样流程，结果不会标为实机完成。完整板卡成绩待连接两台设备并执行上述时长后填写。

[Linux 部署](edge-linux.md) · [下一阶段台架](phase-07-hardware-bench.md)

[ARM64 离线安装包](https://github.com/darkblue/OpenFieldNet/actions/runs/48579308815/artifacts/16421665813) · [原生 ARM64 验证](https://github.com/darkblue/OpenFieldNet/actions/runs/48579308815)
