# Phase 7.4 树莓派局域网通信台架

本轮在普通隔离局域网中发送合成温度。Pi 3B 用 Lite Runtime，Pi 4B 用 Standard Runtime，Windows 用于 Dashboard 和 Xbox 1708 浏览器验证。先保留 Phase 7.2 设备安装和长测记录。Phase 7.4 实机验收状态为 NOT_RUN。

## 安装和准备

1. 按树莓派部署指南安装原生 ARM64 软件包和对应角色。这个额外的本地实验 CLI 需要开发仓库的 Python 3.12 环境。在两台 Pi 上检出本阶段提交，执行 `uv sync --locked --all-packages`。做 Zenoh 轮次时追加 `--extra zenoh`。运行前确认剩余磁盘和时钟状态。测试文件单独放在新目录。
2. 选择一台实验主机作为 broker/router，配置实验 DNS 名 `ofn-lab.lan`，仅解析到私有 LAN 地址。只允许实验子网接入配置的端口。按照下面的例子创建本轮专用 CA 和客户端证书。将服务端证书留在服务端。向每台接收 Pi 安全分发 CA 与它自己的证书和私钥，并把发布身份留给发布端。
3. 每种协议使用独立 UUID。将 UUID、软件提交、节点角色、连接方式、接口、采样时长和速率记入测试记录。

```sh
umask 077
mkdir -p "$PWD/.local/phase74-lan"
python3 -c 'from pathlib import Path; from scripts.bootstrap import provision; provision(Path(".local/phase74-lan/certs"), "ofn-lab.lan", ["bench-pub", "station-fixed-01", "station-fixed-02"])'
RUN=$(python3 -c 'import uuid; print(uuid.uuid4())')
printf '%s\n' "$RUN"
```

### MQTT 服务

在实验主机安装 Mosquitto。使用如下模板，将绝对路径、私有 IP 和实验 UUID 替换为实际值。以普通用户执行 `mosquitto -c /absolute/path/mosquitto-phase74.conf`。仅使用实验 CA 签发的身份。

```text
listener 8883 PRIVATE_LAN_IP
allow_anonymous false
require_certificate true
use_identity_as_username true
cafile /absolute/path/certs/ca.crt
certfile /absolute/path/certs/ofn-lab.lan/tls.crt
keyfile /absolute/path/certs/ofn-lab.lan/tls.key
acl_file /absolute/path/phase74.acl
```

```text
user bench-pub
topic write ofn/lab/phase05/phase74/RUN_UUID/synthetic-temperature
user station-fixed-01
topic read ofn/lab/phase05/phase74/RUN_UUID/synthetic-temperature
user station-fixed-02
topic read ofn/lab/phase05/phase74/RUN_UUID/synthetic-temperature
```

### Zenoh 服务

停止本轮 MQTT 发送后另开一个 UUID。复制 `configs/zenoh-router.json` 到本地实验目录，保留 mTLS、默认拒绝和证书 CN 策略。将监听改为 `tls/PRIVATE_LAN_IP:7447`，将 CA、服务端证书及私钥改为实际绝对路径。裁剪策略，只保留实验发布、订阅及对应 egress 规则，将 key_exprs 缩小至本轮温度键。用已有 Zenoh 1.10.2 router 或仓库脚本运行配置。

```sh
uv run --locked --all-packages --extra zenoh python scripts/zenoh_lab.py .local/phase74-lan/router.json
```

## 启动、测试和报告

以下命令在各自机器的仓库根目录运行。把证书目录改为已分发的路径，为两台 Pi 分别选 `station-fixed-01` 和 `station-fixed-02`。将 `eth0` 改为实际接口。保留独立数据库和接收报告。正常轮先启动两只接收器，确认就绪文件后，再运行发布端。更换协议时将三条命令的 `--transport` 一起改为 `zenoh`。

```sh
mkdir -p .local/phase74-evidence
uv run --locked --all-packages python scripts/phase74_lan.py receive \
  --transport mqtt --host ofn-lab.lan --certs /path/to/client-certs \
  --experiment "$RUN" --identity station-fixed-01 --interface eth0 --seconds 45 \
  --database ".local/phase74-evidence/$RUN-pi3.sqlite" \
  --ready-file ".local/phase74-evidence/$RUN-pi3.ready" \
  --output ".local/phase74-evidence/$RUN-pi3.json"
```

```sh
uv run --locked --all-packages python scripts/phase74_lan.py publish \
  --transport mqtt --host ofn-lab.lan --certs /path/to/publisher-certs \
  --experiment "$RUN" --identity bench-pub --interface eth0 --seconds 30 --hz 10 \
  --output ".local/phase74-evidence/$RUN-publisher.json"
```

基准结束后另开 UUID 单独做断线和恢复。停止一只接收器或其台架回传，保留同轮的数据库和路径日志后再重启。比较每站接收数、重复、乱序、连接事件、CPU、RSS、温度、接口字节及 SQLite/WAL。台架 CLI 接收数据库记录事实，离线积压的应用确认请继续用 Phase 7.2 的边缘历史同步流程验证。可靠的一向时延需要额外同步依据，当前跨设备单向延迟保持未知。Windows 打开 Dashboard 的 Communication Quality 及 Coverage Lab 检视软件证据；Windows 实际输入用 Controller Inspector 和 Xbox 1708 专项验收。

CLI 到时自动关闭连接并写出 JSON。只在本轮结束后用 Ctrl+C 停止前台实验 broker/router。保留接收数据库及报告。共享报告前删除无关系统或网络标识，证书和私钥独立保管。Phase 7.2 原有设备报告仍按独立流程导出。

[树莓派安装指南](raspberry-pi-quickstart.zh-CN.md) · [树莓派长期验收](phase-07-hardware-bench.md) · [Xbox 1708 人工验收](xbox-1708-acceptance.zh-CN.md)
